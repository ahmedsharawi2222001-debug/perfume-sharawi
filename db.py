"""قاعدة البيانات (SQLite). كل المبالغ مخزنة بالقروش كأعداد صحيحة."""
import os
import sqlite3

BASE = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.environ.get("DATA_DIR", os.path.join(BASE, "data"))
DB_PATH = os.path.join(DATA_DIR, "store.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY, role TEXT NOT NULL DEFAULT 'shop' CHECK(role IN ('shop','admin')),
  phone TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL,
  owner_name TEXT NOT NULL, shop_name TEXT NOT NULL DEFAULT '',
  governorate TEXT NOT NULL DEFAULT '', address TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','approved','rejected','suspended')),
  discount_percent REAL NOT NULL DEFAULT 0 CHECK(discount_percent BETWEEN 0 AND 90),
  min_order INTEGER,
  created_at TEXT NOT NULL DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS products(
  id INTEGER PRIMARY KEY, sku TEXT NOT NULL UNIQUE, name TEXT NOT NULL,
  type TEXT NOT NULL, size TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
  image TEXT NOT NULL DEFAULT '', price INTEGER NOT NULL CHECK(price>0),
  stock INTEGER NOT NULL DEFAULT 0 CHECK(stock>=0),
  min_qty INTEGER NOT NULL DEFAULT 1 CHECK(min_qty>=1),
  active INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS price_tiers(
  product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
  min_qty INTEGER NOT NULL CHECK(min_qty>1), price INTEGER NOT NULL CHECK(price>0),
  PRIMARY KEY(product_id,min_qty));
CREATE TABLE IF NOT EXISTS customer_prices(
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
  price INTEGER NOT NULL CHECK(price>0), PRIMARY KEY(user_id,product_id));
CREATE TABLE IF NOT EXISTS orders(
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id),
  status TEXT NOT NULL DEFAULT 'new' CHECK(status IN ('new','preparing','shipped','delivered','cancelled')),
  total INTEGER NOT NULL, address TEXT NOT NULL, notes TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS order_items(
  id INTEGER PRIMARY KEY, order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
  product_id INTEGER NOT NULL REFERENCES products(id),
  sku TEXT NOT NULL, name TEXT NOT NULL, size TEXT NOT NULL,
  qty INTEGER NOT NULL CHECK(qty>0), unit_price INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS order_history(
  id INTEGER PRIMARY KEY, order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
  status TEXT NOT NULL, at TEXT NOT NULL DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ix_orders_user ON orders(user_id);
INSERT OR IGNORE INTO settings VALUES ('min_order','200000'),('min_pieces','12');
"""


def connect():
    os.makedirs(DATA_DIR, exist_ok=True)
    con = sqlite3.connect(DB_PATH, timeout=10, isolation_level=None)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    return con


def init():
    con = connect()
    con.executescript(SCHEMA)
    con.close()
