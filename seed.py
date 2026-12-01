"""python seed.py           -> بيانات تجريبية
python seed.py admin 01XXXXXXXXX  -> إنشاء/تغيير حساب مدير حقيقي"""
import getpass
import os
import sys

from werkzeug.security import generate_password_hash

import db as database

BOTTLE = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 400">
<rect width="400" height="400" fill="#f5f1e8"/><ellipse cx="200" cy="345" rx="95" ry="10" fill="#00000018"/>
{shape}<rect x="178" y="92" width="44" height="30" fill="#b8933f"/><rect x="164" y="48" width="72" height="48" rx="{r}" fill="#141414"/>
<rect x="152" y="205" width="96" height="62" fill="#f8f4ea" stroke="#b8933f" stroke-width="2"/>
<path d="M200 220l16 16-16 16-16-16z" fill="#b8933f"/></svg>"""
SHAPES = ['<rect x="115" y="120" width="170" height="222" rx="18" fill="{c}"/>',
          '<circle cx="200" cy="230" r="112" fill="{c}"/>',
          '<path d="M150 120h100l38 222H112z" fill="{c}"/>']

# رقم، اسم، نوع، حجم، سعر، مخزون، أقل كمية، شرائح، لون
PRODUCTS = [
    ("OUD-101", "عود السلطان", "شرقي", "100 مل", 240, 300, 6, [(24, 220), (72, 200)], "#5b2e14"),
    ("MSK-102", "مسك الصفاء", "مسك", "50 مل", 95, 500, 12, [(48, 85), (144, 78)], "#d8cfc0"),
    ("AMB-103", "عنبر الليل", "عنبر", "100 مل", 210, 180, 6, [(24, 195)], "#a3621b"),
    ("FLR-104", "ورد دمشقي", "زهري", "50 مل", 130, 240, 6, [(36, 118)], "#a94c61"),
    ("FRS-105", "نسيم البحر", "منعش", "100 مل", 160, 15, 6, [(24, 148)], "#2f6d80"),
    ("OIL-106", "زيت العود المركز", "زيت عطري", "12 مل", 320, 90, 3, [(12, 295)], "#3a2412"),
    ("WDY-107", "خشب الصندل", "خشبي", "100 مل", 185, 220, 6, [(24, 170)], "#7a5a36"),
    ("CTR-108", "حمضيات الصباح", "حمضي", "50 مل", 110, 360, 12, [(48, 99)], "#c79a1e"),
]


def add_user(con, role, phone, pw, owner, shop, status, discount=0):
    con.execute("INSERT OR IGNORE INTO users(role,phone,password_hash,owner_name,shop_name,governorate,address,"
                "status,discount_percent) VALUES(?,?,?,?,?,'القاهرة','عنوان تجريبي',?,?)",
                (role, phone, generate_password_hash(pw), owner, shop, status, discount))


def demo():
    database.init()
    con = database.connect()
    if con.execute("SELECT 1 FROM users").fetchone():
        print("قاعدة البيانات بها حسابات بالفعل، لم تُضف بيانات تجريبية.")
        return
    img_dir = os.path.join(database.BASE, "static", "img")
    os.makedirs(img_dir, exist_ok=True)
    for i, (sku, name, kind, size, price, stock, min_qty, tier_list, color) in enumerate(PRODUCTS):
        with open(os.path.join(img_dir, f"{sku}.svg"), "w", encoding="utf-8") as f:
            f.write(BOTTLE.format(shape=SHAPES[i % 3].format(c=color), r=(4, 24, 12)[i % 3]))
        pid = con.execute("INSERT INTO products(sku,name,type,size,image,price,stock,min_qty) VALUES(?,?,?,?,?,?,?,?)",
                          (sku, name, kind, size, f"img/{sku}.svg", price * 100, stock, min_qty)).lastrowid
        for q, v in tier_list:
            con.execute("INSERT INTO price_tiers VALUES(?,?,?)", (pid, q, v * 100))
    add_user(con, "admin", "01000000000", "Admin@12345", "المدير", "الإدارة", "approved")
    add_user(con, "shop", "01111111111", "Shop@12345", "محمد (تجريبي)", "محل التجربة", "approved", 3)
    add_user(con, "shop", "01222222222", "Shop@12345", "علي (تجريبي)", "محل بانتظار الاعتماد", "pending")
    print("تم. المدير 01000000000 / Admin@12345 — المحل 01111111111 / Shop@12345")


def create_admin(phone):
    database.init()
    pw = getpass.getpass("كلمة مرور المدير (8 أحرف على الأقل): ")
    if len(pw) < 8:
        sys.exit("كلمة المرور قصيرة.")
    con = database.connect()
    add_user(con, "admin", phone, pw, "المدير", "الإدارة", "approved")
    con.execute("UPDATE users SET password_hash=?, role='admin', status='approved' WHERE phone=?",
                (generate_password_hash(pw), phone))
    print("تم إنشاء حساب المدير.")


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "admin":
        create_admin(sys.argv[2])
    else:
        demo()
