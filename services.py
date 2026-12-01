"""منطق العمل: التسعير والطلبات والمخزون.
منفصل عن الواجهة حتى يستخدمه لاحقًا المساعد الذكي أو n8n بنفس القواعد والصلاحيات."""

STATUS = {"new": "جديد", "preparing": "قيد التجهيز", "shipped": "تم الشحن",
          "delivered": "تم التسليم", "cancelled": "ملغي"}
TRANSITIONS = {"new": ["preparing", "cancelled"], "preparing": ["shipped", "cancelled"],
               "shipped": ["delivered", "cancelled"], "delivered": [], "cancelled": []}


class OrderError(Exception):
    pass


def can_see_prices(user):
    return bool(user) and (user["role"] == "admin" or user["status"] == "approved")


def setting(db, key):
    row = db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return row["value"] if row else ""


def tiers(db, product_id):
    return db.execute("SELECT min_qty,price FROM price_tiers WHERE product_id=? ORDER BY min_qty",
                      (product_id,)).fetchall()


def unit_price(db, user, product, qty=1):
    """أقل سعر بين: (سعر شريحة الكمية بعد خصم العميل) و(السعر الخاص بالعميل لهذا الصنف)."""
    if not can_see_prices(user):
        raise PermissionError("prices are restricted")
    price = product["price"]
    for t in tiers(db, product["id"]):
        if qty >= t["min_qty"]:
            price = min(price, t["price"])
    price = int(round(price * (100 - user["discount_percent"]) / 100))
    special = db.execute("SELECT price FROM customer_prices WHERE user_id=? AND product_id=?",
                         (user["id"], product["id"])).fetchone()
    return min(price, special["price"]) if special else price


def minimums(db, user):
    amount = user["min_order"] if user["min_order"] is not None else int(setting(db, "min_order") or 0)
    return amount, int(setting(db, "min_pieces") or 0)


def cart_summary(db, user, cart):
    """cart = {product_id(str): qty}. يعيد البنود والإجمالي والمشاكل التي تمنع الإرسال."""
    lines, problems, total, pieces = [], [], 0, 0
    for pid, qty in cart.items():
        p = db.execute("SELECT * FROM products WHERE id=? AND active=1", (pid,)).fetchone()
        if not p:
            problems.append("يوجد صنف في السلة لم يعد متاحًا، احذفه للمتابعة.")
            lines.append({"id": int(pid), "missing": True, "qty": qty})
            continue
        price = unit_price(db, user, p, qty)
        if qty < p["min_qty"]:
            problems.append(f"أقل كمية من «{p['name']}» هي {p['min_qty']} قطعة.")
        if qty > p["stock"]:
            problems.append(f"المتاح من «{p['name']}» هو {p['stock']} قطعة فقط.")
        lines.append({"id": p["id"], "missing": False, "product": p, "qty": qty,
                      "price": price, "subtotal": price * qty})
        total += price * qty
        pieces += qty
    min_amount, min_pieces = minimums(db, user)
    if total < min_amount:
        problems.append(f"الحد الأدنى للطلب {money(min_amount)}، متبقي {money(min_amount - total)}.")
    if pieces < min_pieces:
        problems.append(f"الحد الأدنى {min_pieces} قطعة في الطلب، متبقي {min_pieces - pieces}.")
    return {"lines": lines, "total": total, "pieces": pieces, "problems": problems,
            "min_amount": min_amount, "min_pieces": min_pieces}


def place_order(db, user_id, cart, address, notes=""):
    if not cart:
        raise OrderError("السلة فارغة.")
    if not address.strip():
        raise OrderError("اكتب عنوان التسليم.")
    db.execute("BEGIN IMMEDIATE")  # يمنع بيع نفس المخزون مرتين
    try:
        user = db.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
        if not user or user["role"] != "shop" or user["status"] != "approved":
            raise OrderError("الحساب غير معتمد لإرسال الطلبات.")
        s = cart_summary(db, user, cart)
        if s["problems"]:
            raise OrderError(" ".join(s["problems"]))
        oid = db.execute("INSERT INTO orders(user_id,total,address,notes) VALUES(?,?,?,?)",
                         (user_id, s["total"], address.strip(), notes.strip())).lastrowid
        for line in s["lines"]:
            p = line["product"]
            db.execute("INSERT INTO order_items(order_id,product_id,sku,name,size,qty,unit_price) "
                       "VALUES(?,?,?,?,?,?,?)",
                       (oid, p["id"], p["sku"], p["name"], p["size"], line["qty"], line["price"]))
            db.execute("UPDATE products SET stock=stock-? WHERE id=?", (line["qty"], p["id"]))
        db.execute("INSERT INTO order_history(order_id,status) VALUES(?, 'new')", (oid,))
        db.execute("COMMIT")
        return oid
    except Exception:
        db.execute("ROLLBACK")
        raise


def change_status(db, order_id, new_status):
    db.execute("BEGIN IMMEDIATE")
    try:
        order = db.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
        if not order or new_status not in TRANSITIONS[order["status"]]:
            raise OrderError("لا يمكن تغيير الطلب إلى هذه الحالة.")
        db.execute("UPDATE orders SET status=? WHERE id=?", (new_status, order_id))
        db.execute("INSERT INTO order_history(order_id,status) VALUES(?,?)", (order_id, new_status))
        if new_status == "cancelled":  # إرجاع الكمية للمخزون
            for i in db.execute("SELECT product_id,qty FROM order_items WHERE order_id=?", (order_id,)).fetchall():
                db.execute("UPDATE products SET stock=stock+? WHERE id=?", (i["qty"], i["product_id"]))
        db.execute("COMMIT")
    except Exception:
        db.execute("ROLLBACK")
        raise


def money(piastres):
    value = (piastres or 0) / 100
    text = f"{value:,.2f}".rstrip("0").rstrip(".")
    return f"{text} ج.م"
