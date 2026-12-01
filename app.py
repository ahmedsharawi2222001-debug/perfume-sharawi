import json
import os
import secrets
import threading
import time
import urllib.request
from datetime import datetime, timezone
from functools import wraps
from zoneinfo import ZoneInfo

from flask import (Flask, abort, flash, g, redirect, render_template, request, session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

import db as database
import services as svc

app = Flask(__name__)
database.init()


def _secret():
    if os.environ.get("SECRET_KEY"):
        return os.environ["SECRET_KEY"]
    path = os.path.join(database.DATA_DIR, "secret.key")
    if not os.path.exists(path):
        with open(path, "w") as f:
            f.write(secrets.token_hex(32))
    with open(path) as f:
        return f.read()


app.config.update(SECRET_KEY=_secret(), MAX_CONTENT_LENGTH=3 * 1024 * 1024,
                  SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
                  SESSION_COOKIE_SECURE=os.environ.get("COOKIE_SECURE") == "1")
UPLOADS = os.path.join(app.static_folder, "uploads")
GOVERNORATES = ("القاهرة الجيزة الإسكندرية القليوبية الدقهلية الشرقية الغربية المنوفية البحيرة كفر_الشيخ "
                "دمياط بورسعيد الإسماعيلية السويس الفيوم بني_سويف المنيا أسيوط سوهاج قنا الأقصر أسوان "
                "البحر_الأحمر الوادي_الجديد مطروح شمال_سيناء جنوب_سيناء").replace(" ", ",").replace("_", " ").split(",")
USER_STATUS = {"pending": "بانتظار الاعتماد", "approved": "معتمد", "rejected": "مرفوض", "suspended": "موقوف"}
_fails = {}


@app.template_filter("money")
def money_filter(v):
    return svc.money(v)


@app.template_filter("pounds")
def pounds_filter(v):
    return "" if v is None else f"{v / 100:.2f}".rstrip("0").rstrip(".")


@app.template_filter("localtime")
def localtime(v):
    dt = datetime.strptime(v, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
    try:
        dt = dt.astimezone(ZoneInfo("Africa/Cairo"))
    except Exception:  # ويندوز بدون حزمة tzdata
        pass
    return dt.strftime("%Y/%m/%d %H:%M")


@app.before_request
def load():
    if request.endpoint == "static":
        return
    g.db = database.connect()
    uid = session.get("uid")
    g.user = g.db.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone() if uid else None
    if request.method == "POST":
        sent = request.form.get("csrf", "")
        if not sent or not secrets.compare_digest(sent.encode(), session.get("csrf", "").encode()):
            abort(400, "انتهت صلاحية الصفحة، أعد تحميلها.")


@app.teardown_request
def close(_):
    if "db" in g:
        g.db.close()


@app.context_processor
def inject():
    def csrf():
        if "csrf" not in session:
            session["csrf"] = secrets.token_hex(16)
        return session["csrf"]
    user = g.get("user")
    return dict(user=user, csrf=csrf, STATUS=svc.STATUS, USER_STATUS=USER_STATUS,
                show_prices=svc.can_see_prices(user), cart_count=len(session.get("cart", {})))


def approved_shop(view):
    @wraps(view)
    def wrapped(*a, **kw):
        if not g.user:
            return redirect(url_for("login"))
        if g.user["role"] != "shop" or g.user["status"] != "approved":
            abort(403)
        return view(*a, **kw)
    return wrapped


def logged_in(view):
    @wraps(view)
    def wrapped(*a, **kw):
        if not g.user:
            return redirect(url_for("login"))
        return view(*a, **kw)
    return wrapped


def admin_only(view):
    @wraps(view)
    def wrapped(*a, **kw):
        if not g.user:
            return redirect(url_for("login"))
        if g.user["role"] != "admin":
            abort(403)
        return view(*a, **kw)
    return wrapped


def to_int(value, default=0):
    try:
        return max(0, min(int(str(value).strip()), 1_000_000))
    except ValueError:
        return default


def to_piastres(value):
    try:
        n = float(str(value).strip())
    except ValueError:
        return None
    return int(round(n * 100)) if 0 <= n <= 10_000_000 else None


# ---------------- الحسابات ----------------
@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        f = {k: request.form.get(k, "").strip() for k in
             ("owner_name", "shop_name", "phone", "governorate", "address")}
        pw = request.form.get("password", "")
        error = None
        if not all(f.values()):
            error = "كل الحقول مطلوبة."
        elif not (f["phone"].isascii() and f["phone"].isdigit() and len(f["phone"]) == 11 and f["phone"].startswith("01")):
            error = "رقم الموبايل يجب أن يكون 11 رقمًا إنجليزيًا ويبدأ بـ 01."
        elif len(pw) < 8:
            error = "كلمة المرور 8 أحرف على الأقل."
        elif g.db.execute("SELECT 1 FROM users WHERE phone=?", (f["phone"],)).fetchone():
            error = "هذا الرقم مسجل بالفعل."
        if not error:
            uid = g.db.execute(
                "INSERT INTO users(owner_name,shop_name,phone,governorate,address,password_hash) VALUES(?,?,?,?,?,?)",
                (*f.values(), generate_password_hash(pw))).lastrowid
            session.clear()
            session["uid"] = uid
            flash("تم تسجيل محلك. ستظهر الأسعار بعد اعتماد الإدارة للحساب.", "ok")
            return redirect(url_for("catalog"))
        flash(error, "error")
    return render_template("register.html", governorates=GOVERNORATES)


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        phone = request.form.get("phone", "").strip()
        key = (request.remote_addr, phone)
        recent = [t for t in _fails.get(key, []) if time.time() - t < 600]
        if len(recent) >= 5:
            flash("محاولات كثيرة، انتظر 10 دقائق.", "error")
            return render_template("login.html"), 429
        u = g.db.execute("SELECT * FROM users WHERE phone=?", (phone,)).fetchone()
        if u and check_password_hash(u["password_hash"], request.form.get("password", "")):
            _fails.pop(key, None)
            session.clear()
            session["uid"] = u["id"]
            return redirect(url_for("admin_home" if u["role"] == "admin" else "catalog"))
        _fails[key] = recent + [time.time()]
        flash("رقم الموبايل أو كلمة المرور غير صحيحة.", "error")
    return render_template("login.html")


@app.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("catalog"))


# ---------------- المتجر ----------------
@app.route("/")
def catalog():
    q, kind = request.args.get("q", "").strip(), request.args.get("type", "")
    sql, args = "SELECT * FROM products WHERE active=1", []
    if q:
        sql += " AND (name LIKE ? OR sku LIKE ?)"
        args += [f"%{q}%"] * 2
    if kind:
        sql += " AND type=?"
        args.append(kind)
    items = []
    for p in g.db.execute(sql + " ORDER BY id", args).fetchall():
        d = dict(p)
        # الأسعار لا تُرسل للمتصفح إطلاقًا لغير المعتمدين
        d.pop("price")
        if svc.can_see_prices(g.user):
            d["price"] = svc.unit_price(g.db, g.user, p, p["min_qty"])
            d["tiers"] = [(t["min_qty"], u) for t in svc.tiers(g.db, p["id"])
                          if (u := svc.unit_price(g.db, g.user, p, t["min_qty"])) < d["price"]]
        items.append(d)
    types = [r[0] for r in g.db.execute("SELECT DISTINCT type FROM products WHERE active=1 ORDER BY type")]
    # صور الواجهة فقط، بدون أي أسعار
    shelf = g.db.execute("SELECT id,name,image FROM products WHERE active=1 AND image!='' "
                         "ORDER BY id LIMIT 3").fetchall()
    return render_template("catalog.html", products=items, types=types, q=q, kind=kind, shelf=shelf)


@app.post("/cart/add")
@approved_shop
def cart_add():
    pid, qty = to_int(request.form.get("product_id")), to_int(request.form.get("qty"))
    p = g.db.execute("SELECT * FROM products WHERE id=? AND active=1", (pid,)).fetchone()
    if p and qty:
        cart = session.get("cart", {})
        cart[str(pid)] = min(cart.get(str(pid), 0) + qty, 1_000_000)
        session["cart"] = cart
        flash(f"أضيف «{p['name']}» إلى السلة ({cart[str(pid)]} قطعة).", "ok")
    return redirect(url_for("catalog", q=request.form.get("q") or None, type=request.form.get("type") or None,
                            _anchor=f"p{pid}"))


@app.route("/cart", methods=["GET", "POST"])
@approved_shop
def cart():
    items = session.get("cart", {})
    if request.method == "POST":
        remove = request.form.get("remove")
        for pid in list(items):
            qty = to_int(request.form.get(f"qty_{pid}"), items[pid])
            if pid == remove or qty == 0:
                del items[pid]
            else:
                items[pid] = qty
        session["cart"] = items
        if request.form.get("action") == "order":
            try:
                oid = svc.place_order(g.db, g.user["id"], items, request.form.get("address", "")[:500],
                                      request.form.get("notes", "")[:1000])
            except svc.OrderError as e:
                flash(str(e), "error")
            else:
                session["cart"] = {}
                notify(oid)
                flash(f"تم إرسال الطلب رقم {oid} بنجاح.", "ok")
                return redirect(url_for("order_view", oid=oid))
        return redirect(url_for("cart"))
    return render_template("cart.html", s=svc.cart_summary(g.db, g.user, items))


@app.route("/orders")
@logged_in
def my_orders():
    rows = g.db.execute("SELECT * FROM orders WHERE user_id=? ORDER BY id DESC", (g.user["id"],)).fetchall()
    spent = sum(r["total"] for r in rows if r["status"] != "cancelled")
    return render_template("orders.html", orders=rows, spent=spent)


@app.route("/orders/<int:oid>")
@logged_in
def order_view(oid):
    order = g.db.execute("SELECT o.*,u.shop_name,u.owner_name,u.phone,u.governorate FROM orders o "
                         "JOIN users u ON u.id=o.user_id WHERE o.id=?", (oid,)).fetchone()
    if not order or (g.user["role"] != "admin" and order["user_id"] != g.user["id"]):
        abort(404)
    return render_template(
        "order.html", o=order, next_states=svc.TRANSITIONS[order["status"]],
        items=g.db.execute("SELECT * FROM order_items WHERE order_id=?", (oid,)).fetchall(),
        history=g.db.execute("SELECT * FROM order_history WHERE order_id=? ORDER BY id", (oid,)).fetchall())


@app.post("/orders/<int:oid>/reorder")
@approved_shop
def reorder(oid):
    rows = g.db.execute("SELECT i.product_id,i.qty FROM order_items i JOIN orders o ON o.id=i.order_id "
                        "WHERE o.id=? AND o.user_id=?", (oid, g.user["id"])).fetchall()
    if not rows:
        abort(404)
    session["cart"] = {str(r["product_id"]): r["qty"] for r in rows}
    flash("تم تجهيز السلة بنفس الأصناف بالأسعار الحالية.", "ok")
    return redirect(url_for("cart"))


def notify(order_id):
    """إشعار اختياري بالطلب الجديد إلى n8n (متغير البيئة ORDER_WEBHOOK_URL)."""
    url = os.environ.get("ORDER_WEBHOOK_URL")
    if not url:
        return
    o = g.db.execute("SELECT o.id,o.total,o.address,u.shop_name,u.phone FROM orders o "
                     "JOIN users u ON u.id=o.user_id WHERE o.id=?", (order_id,)).fetchone()
    body = {"order_id": o["id"], "total_egp": o["total"] / 100, "shop": o["shop_name"],
            "phone": o["phone"], "address": o["address"],
            "items": [{"sku": i["sku"], "name": i["name"], "qty": i["qty"], "unit_price_egp": i["unit_price"] / 100}
                      for i in g.db.execute("SELECT * FROM order_items WHERE order_id=?", (order_id,))]}

    def send():
        try:
            urllib.request.urlopen(urllib.request.Request(
                url, json.dumps(body).encode(), {"Content-Type": "application/json"}), timeout=8)
        except Exception as e:
            app.logger.warning("webhook failed: %s", e)
    threading.Thread(target=send, daemon=True).start()


# ---------------- الإدارة ----------------
@app.route("/admin")
@admin_only
def admin_home():
    one = lambda sql: g.db.execute(sql).fetchone()[0]
    return render_template(
        "admin/home.html",
        new_orders=one("SELECT COUNT(*) FROM orders WHERE status='new'"),
        pending=one("SELECT COUNT(*) FROM users WHERE role='shop' AND status='pending'"),
        low=g.db.execute("SELECT * FROM products WHERE active=1 AND stock<=20 ORDER BY stock").fetchall(),
        sales=one("SELECT COALESCE(SUM(total),0) FROM orders WHERE status='delivered'"),
        orders=g.db.execute("SELECT o.*,u.shop_name FROM orders o JOIN users u ON u.id=o.user_id "
                            "ORDER BY o.id DESC LIMIT 8").fetchall())


@app.route("/admin/orders")
@admin_only
def admin_orders():
    st = request.args.get("status", "")
    sql = "SELECT o.*,u.shop_name FROM orders o JOIN users u ON u.id=o.user_id"
    args = []
    if st in svc.STATUS:
        sql += " WHERE o.status=?"
        args = [st]
    return render_template("admin/orders.html", orders=g.db.execute(sql + " ORDER BY o.id DESC", args).fetchall(), st=st)


@app.post("/admin/orders/<int:oid>/status")
@admin_only
def admin_order_status(oid):
    try:
        svc.change_status(g.db, oid, request.form.get("status", ""))
        flash("تم تحديث حالة الطلب.", "ok")
    except svc.OrderError as e:
        flash(str(e), "error")
    return redirect(url_for("order_view", oid=oid))


@app.route("/admin/products")
@admin_only
def admin_products():
    return render_template("admin/products.html",
                           products=g.db.execute("SELECT * FROM products ORDER BY id DESC").fetchall())


def save_image(file):
    if not file or not file.filename:
        return None
    head = file.stream.read(12)
    file.stream.seek(0)
    if head.startswith(b"\xff\xd8\xff"):
        ext = "jpg"
    elif head.startswith(b"\x89PNG\r\n\x1a\n"):
        ext = "png"
    elif head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        ext = "webp"
    else:
        raise ValueError("الصورة يجب أن تكون JPG أو PNG أو WEBP.")
    os.makedirs(UPLOADS, exist_ok=True)
    name = f"{secrets.token_hex(12)}.{ext}"
    file.save(os.path.join(UPLOADS, name))
    return f"uploads/{name}"


def parse_tiers(text, base):
    result = {}
    for line in text.splitlines():
        if not line.strip():
            continue
        parts = line.replace("=", " ").replace(":", " ").split()
        if len(parts) != 2:
            raise ValueError("اكتب كل شريحة في سطر: الكمية ثم السعر. مثال: 24 170")
        qty, price = to_int(parts[0]), to_piastres(parts[1])
        if qty < 2 or not price or price >= base:
            raise ValueError("كمية الشريحة 2 على الأقل، وسعرها أقل من السعر الأساسي.")
        result[qty] = price
    return result


@app.route("/admin/products/new", methods=["GET", "POST"])
@app.route("/admin/products/<int:pid>", methods=["GET", "POST"])
@admin_only
def admin_product(pid=None):
    p = g.db.execute("SELECT * FROM products WHERE id=?", (pid,)).fetchone() if pid else None
    if pid and not p:
        abort(404)
    form = dict(p) if p else {"active": 1, "min_qty": 6, "stock": 0}
    if p:
        form["price"] = pounds_filter(p["price"])
        form["tiers"] = "\n".join(f"{t['min_qty']} {pounds_filter(t['price'])}" for t in svc.tiers(g.db, pid))
    if request.method == "POST":
        form.update({k: request.form.get(k, "").strip() for k in
                     ("sku", "name", "type", "size", "description", "price", "stock", "min_qty", "tiers")})
        form["active"] = 1 if request.form.get("active") else 0
        try:
            price = to_piastres(form["price"])
            if not all(form[k] for k in ("sku", "name", "type", "size")) or not price:
                raise ValueError("رقم المنتج والاسم والنوع والحجم والسعر مطلوبة.")
            tier_map = parse_tiers(form["tiers"], price)
            if g.db.execute("SELECT 1 FROM products WHERE sku=? AND id IS NOT ?", (form["sku"], pid)).fetchone():
                raise ValueError("رقم المنتج مستخدم لصنف آخر.")
            image = save_image(request.files.get("image")) or (p["image"] if p else "")
            values = (form["sku"], form["name"], form["type"], form["size"], form["description"], image, price,
                      to_int(form["stock"]), max(1, to_int(form["min_qty"], 1)), form["active"])
            g.db.execute("BEGIN IMMEDIATE")
            if p:
                g.db.execute("UPDATE products SET sku=?,name=?,type=?,size=?,description=?,image=?,price=?,"
                             "stock=?,min_qty=?,active=? WHERE id=?", (*values, pid))
            else:
                pid = g.db.execute("INSERT INTO products(sku,name,type,size,description,image,price,stock,"
                                   "min_qty,active) VALUES(?,?,?,?,?,?,?,?,?,?)", values).lastrowid
            g.db.execute("DELETE FROM price_tiers WHERE product_id=?", (pid,))
            g.db.executemany("INSERT INTO price_tiers VALUES(?,?,?)", [(pid, q, v) for q, v in tier_map.items()])
            g.db.execute("COMMIT")
            flash("تم حفظ المنتج.", "ok")
            return redirect(url_for("admin_products"))
        except ValueError as e:
            flash(str(e), "error")
    return render_template("admin/product.html", p=p, f=form)


@app.route("/admin/customers")
@admin_only
def admin_customers():
    rows = g.db.execute(
        "SELECT u.*, COUNT(o.id) AS n, COALESCE(SUM(o.total),0) AS spent FROM users u "
        "LEFT JOIN orders o ON o.user_id=u.id AND o.status!='cancelled' WHERE u.role='shop' "
        "GROUP BY u.id ORDER BY u.status='pending' DESC, u.id DESC").fetchall()
    return render_template("admin/customers.html", customers=rows)


@app.route("/admin/customers/<int:uid>", methods=["GET", "POST"])
@admin_only
def admin_customer(uid):
    c = g.db.execute("SELECT * FROM users WHERE id=? AND role='shop'", (uid,)).fetchone()
    if not c:
        abort(404)
    if request.method == "POST":
        action = request.form.get("action")
        if action == "account":
            status = request.form.get("status")
            try:
                discount = float(request.form.get("discount") or 0)
            except ValueError:
                discount = -1
            min_text = request.form.get("min_order", "").strip()
            min_order = to_piastres(min_text) if min_text else None
            if status not in USER_STATUS or not 0 <= discount <= 90 or (min_text and min_order is None):
                flash("راجع القيم: الخصم من 0 إلى 90%.", "error")
            else:
                g.db.execute("UPDATE users SET status=?,discount_percent=?,min_order=? WHERE id=?",
                             (status, discount, min_order, uid))
                flash("تم حفظ بيانات العميل.", "ok")
        elif action == "price":
            pid, price = to_int(request.form.get("product_id")), to_piastres(request.form.get("price"))
            if price and g.db.execute("SELECT 1 FROM products WHERE id=?", (pid,)).fetchone():
                g.db.execute("INSERT OR REPLACE INTO customer_prices VALUES(?,?,?)", (uid, pid, price))
                flash("تم حفظ السعر الخاص.", "ok")
            else:
                flash("اختر المنتج واكتب سعرًا صحيحًا.", "error")
        elif action == "delete_price":
            g.db.execute("DELETE FROM customer_prices WHERE user_id=? AND product_id=?",
                         (uid, to_int(request.form.get("product_id"))))
        elif action == "password":
            temp = secrets.token_urlsafe(8)
            g.db.execute("UPDATE users SET password_hash=? WHERE id=?", (generate_password_hash(temp), uid))
            flash(f"كلمة المرور المؤقتة: {temp} (تظهر مرة واحدة).", "ok")
        return redirect(url_for("admin_customer", uid=uid))
    return render_template(
        "admin/customer.html", c=c,
        prices=g.db.execute("SELECT cp.*,p.name,p.sku,p.size,p.price AS base FROM customer_prices cp "
                            "JOIN products p ON p.id=cp.product_id WHERE cp.user_id=?", (uid,)).fetchall(),
        products=g.db.execute("SELECT * FROM products WHERE active=1 ORDER BY name").fetchall(),
        orders=g.db.execute("SELECT * FROM orders WHERE user_id=? ORDER BY id DESC", (uid,)).fetchall())


@app.route("/admin/settings", methods=["GET", "POST"])
@admin_only
def admin_settings():
    if request.method == "POST":
        amount = to_piastres(request.form.get("min_order") or 0)
        if amount is None:
            flash("اكتب مبلغًا صحيحًا.", "error")
        else:
            for k, v in (("min_order", amount), ("min_pieces", to_int(request.form.get("min_pieces")))):
                g.db.execute("UPDATE settings SET value=? WHERE key=?", (str(v), k))
            flash("تم حفظ الإعدادات.", "ok")
        return redirect(url_for("admin_settings"))
    return render_template("admin/settings.html", min_order=int(svc.setting(g.db, "min_order")),
                           min_pieces=svc.setting(g.db, "min_pieces"))


@app.errorhandler(403)
@app.errorhandler(404)
@app.errorhandler(413)
@app.errorhandler(400)
def error_page(e):
    messages = {403: "ليست لديك صلاحية لهذه الصفحة.", 404: "الصفحة غير موجودة.",
                413: "حجم الصورة أكبر من 3 ميجابايت.", 400: "طلب غير صالح، أعد تحميل الصفحة."}
    return render_template("error.html", message=messages[e.code]), e.code


if __name__ == "__main__":
    app.run(host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", 5000)))
