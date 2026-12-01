"""اختبارات: python -m unittest -v (تعمل على قاعدة مؤقتة ولا تمس بياناتك)."""
import contextlib
import io
import os
import re
import tempfile
import unittest

os.environ["DATA_DIR"] = tempfile.mkdtemp()
os.environ.pop("ORDER_WEBHOOK_URL", None)

import db  # noqa: E402
import seed  # noqa: E402
import services as svc  # noqa: E402
from app import app  # noqa: E402

with contextlib.redirect_stdout(io.StringIO()):
    seed.demo()


def client(phone=None, pw="Shop@12345"):
    c = app.test_client()
    if phone:
        assert post(c, "/login", {"phone": phone, "password": pw}).status_code == 302
    return c


def post(c, url, data=None, **kw):
    c.get("/login")
    with c.session_transaction() as s:
        token = s["csrf"]
    return c.post(url, data={**(data or {}), "csrf": token}, **kw)


def q(sql, *args):
    con = db.connect()
    row = con.execute(sql, args).fetchone()
    con.close()
    return row


class StoreTest(unittest.TestCase):
    def test_1_prices_hidden(self):
        for c in (client(), client("01222222222")):
            html = c.get("/").get_data(as_text=True)
            self.assertNotIn("ج.م", html)
            self.assertNotIn('class="price"', html)
            self.assertIn(c.get("/cart").status_code, (302, 403))
        self.assertEqual(post(client("01222222222"), "/cart/add", {"product_id": 1, "qty": 50}).status_code, 403)
        self.assertIn("ج.م", client("01111111111").get("/").get_data(as_text=True))

    def test_2_permissions_and_csrf(self):
        shop = client("01111111111")
        for url in ("/admin", "/admin/products", "/admin/customers", "/admin/settings"):
            self.assertEqual(shop.get(url).status_code, 403)
        self.assertEqual(shop.post("/cart/add", data={"product_id": 1, "qty": 6}).status_code, 400)

    def test_3_pricing(self):
        con = db.connect()
        u = con.execute("SELECT * FROM users WHERE phone='01111111111'").fetchone()
        p = con.execute("SELECT * FROM products WHERE sku='OUD-101'").fetchone()
        self.assertEqual(svc.unit_price(con, u, p, 6), 23280)   # 240 - 3%
        self.assertEqual(svc.unit_price(con, u, p, 24), 21340)  # 220 - 3%
        con.execute("INSERT INTO customer_prices VALUES(?,?,?)", (u["id"], p["id"], 21000))
        self.assertEqual(svc.unit_price(con, u, p, 6), 21000)
        self.assertEqual(svc.unit_price(con, u, p, 72), 19400)  # الشريحة أرخص من الخاص
        con.execute("DELETE FROM customer_prices")
        with self.assertRaises(PermissionError):
            svc.unit_price(con, None, p)
        con.close()

    def test_4_order_cycle(self):
        shop, admin = client("01111111111"), client("01000000000", "Admin@12345")
        stock = q("SELECT stock FROM products WHERE id=1")[0]
        post(shop, "/cart/add", {"product_id": 1, "qty": 6})
        r = post(shop, "/cart", {"action": "order", "qty_1": 6, "address": "x"}, follow_redirects=True)
        self.assertIn("الحد الأدنى", r.get_data(as_text=True))
        self.assertIsNone(q("SELECT id FROM orders"))
        r = post(shop, "/cart", {"action": "order", "qty_1": 24, "address": "القاهرة"})
        oid = int(re.search(r"/orders/(\d+)", r.location).group(1))
        self.assertEqual(q("SELECT stock FROM products WHERE id=1")[0], stock - 24)
        self.assertEqual(q("SELECT total FROM orders WHERE id=?", oid)[0], 21340 * 24)
        self.assertEqual(shop.get(f"/orders/{oid}").status_code, 200)
        self.assertEqual(client("01222222222").get(f"/orders/{oid}").status_code, 404)
        post(admin, f"/admin/orders/{oid}/status", {"status": "delivered"})  # قفز غير مسموح
        self.assertEqual(q("SELECT status FROM orders WHERE id=?", oid)[0], "new")
        post(admin, f"/admin/orders/{oid}/status", {"status": "preparing"})
        post(admin, f"/admin/orders/{oid}/status", {"status": "cancelled"})
        post(admin, f"/admin/orders/{oid}/status", {"status": "cancelled"})
        self.assertEqual(q("SELECT stock FROM products WHERE id=1")[0], stock)

    def test_5_over_stock(self):
        con = db.connect()
        uid = con.execute("SELECT id FROM users WHERE phone='01111111111'").fetchone()[0]
        with self.assertRaises(svc.OrderError):
            svc.place_order(con, uid, {"5": 100}, "x")
        con.close()

    def test_6_register_approve(self):
        c = client()
        post(c, "/register", {"owner_name": "a", "shop_name": "b", "phone": "01555555555",
                              "governorate": "الجيزة", "address": "c", "password": "password1",
                              "role": "admin", "status": "approved"})
        row = q("SELECT * FROM users WHERE phone='01555555555'")
        self.assertEqual((row["role"], row["status"]), ("shop", "pending"))
        admin = client("01000000000", "Admin@12345")
        post(admin, f"/admin/customers/{row['id']}",
             {"action": "account", "status": "approved", "discount": "5", "min_order": ""})
        self.assertIn("ج.م", c.get("/").get_data(as_text=True))

    def test_7_admin_products_and_pages(self):
        admin = client("01000000000", "Admin@12345")
        data = {"sku": "NEW-1", "name": "جديد", "type": "شرقي", "size": "50 مل", "price": "100.5",
                "tiers": "24 90", "stock": "10", "min_qty": "2", "active": "on"}
        self.assertEqual(post(admin, "/admin/products/new", data).status_code, 302)
        row = q("SELECT * FROM products WHERE sku='NEW-1'")
        self.assertEqual(row["price"], 10050)
        bad = {**data, "sku": "NEW-2", "image": (io.BytesIO(b"<svg onload=x>"), "a.png")}
        self.assertEqual(post(admin, "/admin/products/new", bad, content_type="multipart/form-data").status_code, 200)
        self.assertIsNone(q("SELECT 1 FROM products WHERE sku='NEW-2'"))
        post(admin, "/admin/settings", {"min_order": "2000", "min_pieces": "12"})
        self.assertEqual(q("SELECT value FROM settings WHERE key='min_order'")[0], "200000")
        for url in ("/admin", "/admin/orders", "/admin/products", f"/admin/products/{row['id']}",
                    "/admin/customers", "/admin/customers/2", "/admin/settings"):
            self.assertEqual(admin.get(url).status_code, 200, url)


if __name__ == "__main__":
    unittest.main()
