"""يضيف عطور المتجر مرة واحدة ويخفي المنتجات التجريبية. لا يغير صنفًا موجودًا بنفس رقم المنتج."""
import db as database
from seed import PRODUCTS as DEMO

# رقم المنتج، الاسم، النوع (راجعه من لوحة الإدارة)
ITEMS = [
    ("LTF-ASAD-ZNZ", "أسد زنجبار - لطافة", "منعش"),
    ("LTF-ANA-RGE", "أنا الأبيض روج - لطافة", "زهري"),
    ("LTF-KHAMRAH", "خمرة - لطافة", "شرقي"),
    ("OUD-THAMEEN", "عود ثمين", "عود"),
]


def add():
    database.init()
    con = database.connect()
    added = 0
    for sku, name, kind in ITEMS:
        # المخزون 100 قيمة مؤقتة للتجربة
        added += con.execute(
            "INSERT OR IGNORE INTO products(sku,name,type,size,image,price,stock,min_qty) "
            "VALUES(?,?,?,'100 مل',?,100000,100,1)", (sku, name, kind, f"img/{sku}.webp")).rowcount
    # تحديث النسخ السابقة التي أُضيفت بدون حجم
    con.executemany("UPDATE products SET size='100 مل' WHERE sku=? AND size='الحجم غير محدد'",
                    [(i[0],) for i in ITEMS])
    if added:
        con.executemany("UPDATE products SET active=0 WHERE sku=?", [(d[0],) for d in DEMO])
    con.close()
    print(f"أضيف {added} منتج.")


if __name__ == "__main__":
    add()
