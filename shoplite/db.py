"""SQLite storage for ShopLite.

One connection per request. Writes that must be atomic (checkout) use
BEGIN IMMEDIATE so two checkouts cannot both read the same stock.
"""
import os
import sqlite3
from contextlib import contextmanager

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    email TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    password_hash TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    token TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS products (
    id INTEGER PRIMARY KEY,
    sku TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    category TEXT NOT NULL,
    price_cents INTEGER NOT NULL CHECK (price_cents > 0),
    stock INTEGER NOT NULL CHECK (stock >= 0),
    description TEXT NOT NULL DEFAULT '',
    listed INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS cart_items (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    product_id INTEGER NOT NULL REFERENCES products(id),
    qty INTEGER NOT NULL CHECK (qty > 0),
    PRIMARY KEY (user_id, product_id)
);
CREATE TABLE IF NOT EXISTS promo_codes (
    code TEXT PRIMARY KEY,
    percent_off INTEGER NOT NULL CHECK (percent_off BETWEEN 1 AND 90),
    active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS orders (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    subtotal_cents INTEGER NOT NULL,
    discount_cents INTEGER NOT NULL,
    total_cents INTEGER NOT NULL,
    promo_code TEXT,
    idempotency_key TEXT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    UNIQUE (user_id, idempotency_key)
);
CREATE TABLE IF NOT EXISTS order_items (
    order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
    product_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    price_cents INTEGER NOT NULL,
    qty INTEGER NOT NULL
);
"""

# The catalog that every test run starts from. Tests that change stock
# create their own products instead of touching these rows.
BASE_PRODUCTS = [
    ("KB-001", "Mechanical Keyboard", "Peripherals", 8900, 40, "Hot-swappable switches, 87 keys."),
    ("MS-002", "Wireless Mouse", "Peripherals", 2900, 60, "Silent clicks, 70 hour battery."),
    ("HS-003", "Noise Cancelling Headset", "Audio", 12900, 25, "Over-ear, boom microphone."),
    ("SP-004", "Desk Speakers", "Audio", 5900, 30, "Pair of 20 W speakers."),
    ("MN-005", "27 inch Monitor", "Displays", 24900, 15, "1440p, 144 Hz IPS panel."),
    ("MN-006", "Portable Monitor", "Displays", 15900, 20, "15.6 inch USB-C display."),
    ("CB-007", "USB-C Cable", "Accessories", 900, 200, "2 m braided cable, 100 W."),
    ("DK-008", "Laptop Dock", "Accessories", 13900, 12, "Dual display, 90 W charging."),
    ("WC-009", "1080p Webcam", "Video", 4900, 35, "Autofocus, privacy shutter."),
    ("LT-010", "Key Light", "Video", 7900, 18, "Dimmable LED panel."),
    ("MP-011", "Desk Mat", "Accessories", 1900, 80, "90 x 40 cm, stitched edges."),
    ("MC-012", "USB Microphone", "Audio", 9900, 22, "Cardioid condenser."),
]

BASE_PROMOS = [("WELCOME10", 10), ("HALFOFF", 50)]


def db_path() -> str:
    return os.environ.get("SHOPLITE_DB", "shoplite.db")


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(db_path(), timeout=10, isolation_level=None, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 10000")
    return conn


@contextmanager
def transaction(conn: sqlite3.Connection, immediate: bool = False):
    conn.execute("BEGIN IMMEDIATE" if immediate else "BEGIN")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    else:
        conn.execute("COMMIT")


def init_db() -> None:
    conn = connect()
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.executescript(SCHEMA)
        if conn.execute("SELECT COUNT(*) FROM products").fetchone()[0] == 0:
            seed(conn)
    finally:
        conn.close()


def seed(conn: sqlite3.Connection) -> None:
    with transaction(conn):
        conn.executemany(
            "INSERT INTO products (sku, name, category, price_cents, stock, description) VALUES (?, ?, ?, ?, ?, ?)",
            BASE_PRODUCTS,
        )
        conn.executemany("INSERT INTO promo_codes (code, percent_off) VALUES (?, ?)", BASE_PROMOS)


def reset() -> None:
    """Wipe all data and load the base catalog again."""
    conn = connect()
    try:
        with transaction(conn, immediate=True):
            for table in ("order_items", "orders", "cart_items", "sessions", "users", "promo_codes", "products"):
                conn.execute(f"DELETE FROM {table}")
        seed(conn)
    finally:
        conn.close()
