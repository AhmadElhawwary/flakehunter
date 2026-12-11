"""ShopLite web app: JSON API under /api and small HTML pages that call it."""
import hashlib
import hmac
import os
import random
import secrets
import sqlite3
import time
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field

from . import db

HERE = os.path.dirname(__file__)
templates = Jinja2Templates(directory=os.path.join(HERE, "templates"))

PBKDF2_ROUNDS = 20_000  # low on purpose: tests create many users
SESSION_COOKIE = "session"
PAGE_SIZE_MAX = 50


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, details: dict | None = None):
        self.status, self.code, self.message, self.details = status, code, message, details or {}


def error_body(code: str, message: str, details: dict | None = None) -> dict:
    return {"error": {"code": code, "message": message, "details": details or {}}}


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init_db()
    yield


app = FastAPI(title="ShopLite", version="1.0.0", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=os.path.join(HERE, "static")), name="static")


@app.exception_handler(ApiError)
async def api_error_handler(request: Request, exc: ApiError):
    return JSONResponse(error_body(exc.code, exc.message, exc.details), status_code=exc.status)


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError):
    fields = {".".join(str(p) for p in e["loc"][1:]) or "body": e["msg"] for e in exc.errors()}
    return JSONResponse(error_body("validation_error", "The request is not valid.", {"fields": fields}), status_code=422)


# ---------------------------------------------------------------- helpers

def get_conn():
    conn = db.connect()
    try:
        yield conn
    finally:
        conn.close()


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, PBKDF2_ROUNDS)
    return f"{salt.hex()}${digest.hex()}"


def check_password(password: str, stored: str) -> bool:
    salt_hex, digest_hex = stored.split("$")
    candidate = hash_password(password, bytes.fromhex(salt_hex)).split("$")[1]
    return hmac.compare_digest(candidate, digest_hex)


def token_from_request(request: Request) -> str | None:
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return request.cookies.get(SESSION_COOKIE)


def optional_user(request: Request, conn: sqlite3.Connection = Depends(get_conn)) -> sqlite3.Row | None:
    token = token_from_request(request)
    if not token:
        return None
    return conn.execute(
        "SELECT u.* FROM sessions s JOIN users u ON u.id = s.user_id WHERE s.token = ?", (token,)
    ).fetchone()


def current_user(user: sqlite3.Row | None = Depends(optional_user)) -> sqlite3.Row:
    if user is None:
        raise ApiError(401, "unauthorized", "Please log in.")
    return user


def product_json(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"], "sku": row["sku"], "name": row["name"], "category": row["category"],
        "price_cents": row["price_cents"], "stock": row["stock"], "description": row["description"],
    }


def cart_json(conn: sqlite3.Connection, user_id: int) -> dict:
    rows = conn.execute(
        """SELECT c.product_id, c.qty, p.name, p.price_cents, p.stock FROM cart_items c
           JOIN products p ON p.id = c.product_id WHERE c.user_id = ? ORDER BY p.name""",
        (user_id,),
    ).fetchall()
    items = [
        {"product_id": r["product_id"], "name": r["name"], "price_cents": r["price_cents"], "qty": r["qty"],
         "line_total_cents": r["price_cents"] * r["qty"], "in_stock": r["stock"] >= r["qty"]}
        for r in rows
    ]
    return {"items": items, "item_count": sum(i["qty"] for i in items),
            "subtotal_cents": sum(i["line_total_cents"] for i in items)}


def order_json(conn: sqlite3.Connection, order: sqlite3.Row) -> dict:
    items = conn.execute(
        "SELECT product_id, name, price_cents, qty FROM order_items WHERE order_id = ? ORDER BY name", (order["id"],)
    ).fetchall()
    return {
        "id": order["id"], "created_at": order["created_at"], "promo_code": order["promo_code"],
        "subtotal_cents": order["subtotal_cents"], "discount_cents": order["discount_cents"],
        "total_cents": order["total_cents"], "items": [dict(i) for i in items],
    }


def find_promo(conn: sqlite3.Connection, code: str) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM promo_codes WHERE code = ? AND active = 1", (code.strip().upper(),)
    ).fetchone()


# ---------------------------------------------------------------- health

@app.get("/healthz")
def healthz(conn: sqlite3.Connection = Depends(get_conn)):
    conn.execute("SELECT 1").fetchone()
    return {"status": "ok"}


# ---------------------------------------------------------------- auth

class RegisterIn(BaseModel):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=200)
    name: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=8, max_length=128)


class LoginIn(BaseModel):
    email: str
    password: str


@app.post("/api/auth/register", status_code=201)
def register(body: RegisterIn, conn: sqlite3.Connection = Depends(get_conn)):
    email = body.email.strip().lower()
    try:
        cur = conn.execute(
            "INSERT INTO users (email, name, password_hash) VALUES (?, ?, ?)",
            (email, body.name.strip(), hash_password(body.password)),
        )
    except sqlite3.IntegrityError:
        raise ApiError(409, "email_taken", "An account with this email already exists.")
    return {"id": cur.lastrowid, "email": email, "name": body.name.strip()}


@app.post("/api/auth/login")
def login(body: LoginIn, conn: sqlite3.Connection = Depends(get_conn)):
    user = conn.execute("SELECT * FROM users WHERE email = ?", (body.email.strip().lower(),)).fetchone()
    if user is None or not check_password(body.password, user["password_hash"]):
        raise ApiError(401, "invalid_credentials", "Email or password is wrong.")
    token = secrets.token_urlsafe(32)
    conn.execute("INSERT INTO sessions (token, user_id) VALUES (?, ?)", (token, user["id"]))
    response = JSONResponse({"token": token, "user": {"id": user["id"], "email": user["email"], "name": user["name"]}})
    response.set_cookie(SESSION_COOKIE, token, httponly=True, samesite="lax", path="/")
    return response


@app.post("/api/auth/logout", status_code=204)
def logout(request: Request, conn: sqlite3.Connection = Depends(get_conn)):
    token = token_from_request(request)
    if token:
        conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
    response = Response(status_code=204)  # a 204 must have no body at all
    response.delete_cookie(SESSION_COOKIE, path="/")
    return response


@app.get("/api/me")
def me(user: sqlite3.Row = Depends(current_user)):
    return {"id": user["id"], "email": user["email"], "name": user["name"]}


# ---------------------------------------------------------------- catalog

SORTS = {"name": "name ASC", "price_asc": "price_cents ASC, name ASC", "price_desc": "price_cents DESC, name ASC"}


@app.get("/api/products")
def list_products(q: str = "", category: str = "", sort: str = "name", page: int = 1, page_size: int = 20,
                  conn: sqlite3.Connection = Depends(get_conn)):
    if sort not in SORTS:
        raise ApiError(422, "validation_error", "Unknown sort.", {"fields": {"sort": f"one of {sorted(SORTS)}"}})
    if page < 1 or not 1 <= page_size <= PAGE_SIZE_MAX:
        raise ApiError(422, "validation_error", "Bad paging.", {"fields": {"page_size": f"1 to {PAGE_SIZE_MAX}"}})
    where, args = ["listed = 1"], []
    if q.strip():
        where.append("(name LIKE ? OR description LIKE ? OR sku LIKE ?)")
        like = f"%{q.strip()}%"
        args += [like, like, like]
    if category:
        where.append("category = ?")
        args.append(category)
    clause = " AND ".join(where)
    total = conn.execute(f"SELECT COUNT(*) FROM products WHERE {clause}", args).fetchone()[0]
    rows = conn.execute(
        f"SELECT * FROM products WHERE {clause} ORDER BY {SORTS[sort]} LIMIT ? OFFSET ?",
        args + [page_size, (page - 1) * page_size],
    ).fetchall()
    return {"items": [product_json(r) for r in rows], "total": total, "page": page, "page_size": page_size}


@app.get("/api/categories")
def categories(conn: sqlite3.Connection = Depends(get_conn)):
    rows = conn.execute("SELECT DISTINCT category FROM products WHERE listed = 1 ORDER BY category").fetchall()
    return {"items": [r[0] for r in rows]}


@app.get("/api/products/{product_id}")
def get_product(product_id: int, conn: sqlite3.Connection = Depends(get_conn)):
    row = conn.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
    if row is None:
        raise ApiError(404, "not_found", "Product not found.")
    return product_json(row)


@app.get("/api/recommendations")
def recommendations(product_id: int, conn: sqlite3.Connection = Depends(get_conn)):
    """Products from the same category. CHAOS_MAX_DELAY_MS adds a random delay,
    which is how the flaky-test demo makes a race between the page and the API."""
    max_delay = int(os.environ.get("CHAOS_MAX_DELAY_MS", "0"))
    if max_delay > 0:
        time.sleep(random.uniform(0, max_delay) / 1000)
    row = conn.execute("SELECT category FROM products WHERE id = ?", (product_id,)).fetchone()
    if row is None:
        raise ApiError(404, "not_found", "Product not found.")
    rows = conn.execute(
        "SELECT * FROM products WHERE category = ? AND id != ? AND listed = 1 ORDER BY name LIMIT 3",
        (row["category"], product_id),
    ).fetchall()
    return {"items": [product_json(r) for r in rows]}


# ---------------------------------------------------------------- cart

class CartQtyIn(BaseModel):
    qty: int = Field(ge=0, le=99)


@app.get("/api/cart")
def get_cart(user=Depends(current_user), conn: sqlite3.Connection = Depends(get_conn)):
    return cart_json(conn, user["id"])


@app.put("/api/cart/items/{product_id}")
def set_cart_item(product_id: int, body: CartQtyIn, user=Depends(current_user),
                  conn: sqlite3.Connection = Depends(get_conn)):
    # Unlisted products can still be bought from a direct link (tests use this).
    product = conn.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
    if product is None:
        raise ApiError(404, "not_found", "Product not found.")
    if body.qty == 0:
        conn.execute("DELETE FROM cart_items WHERE user_id = ? AND product_id = ?", (user["id"], product_id))
    elif body.qty > product["stock"]:
        raise ApiError(409, "insufficient_stock", f"Only {product['stock']} left.",
                       {"product_id": product_id, "available": product["stock"]})
    else:
        conn.execute(
            """INSERT INTO cart_items (user_id, product_id, qty) VALUES (?, ?, ?)
               ON CONFLICT (user_id, product_id) DO UPDATE SET qty = excluded.qty""",
            (user["id"], product_id, body.qty),
        )
    return cart_json(conn, user["id"])


@app.delete("/api/cart/items/{product_id}")
def remove_cart_item(product_id: int, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_conn)):
    conn.execute("DELETE FROM cart_items WHERE user_id = ? AND product_id = ?", (user["id"], product_id))
    return cart_json(conn, user["id"])


@app.get("/api/promo/{code}")
def check_promo(code: str, conn: sqlite3.Connection = Depends(get_conn)):
    promo = find_promo(conn, code)
    if promo is None:
        raise ApiError(404, "invalid_promo", "This promo code is not valid.")
    return {"code": promo["code"], "percent_off": promo["percent_off"]}


# ---------------------------------------------------------------- orders

class OrderIn(BaseModel):
    promo_code: str | None = Field(default=None, max_length=40)


@app.post("/api/orders", status_code=201)
def place_order(body: OrderIn, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_conn),
                idempotency_key: str | None = Header(default=None, max_length=100)):
    with db.transaction(conn, immediate=True):
        if idempotency_key:
            existing = conn.execute(
                "SELECT * FROM orders WHERE user_id = ? AND idempotency_key = ?", (user["id"], idempotency_key)
            ).fetchone()
            if existing is not None:
                return JSONResponse(order_json(conn, existing), status_code=200)
        lines = conn.execute(
            """SELECT c.product_id, c.qty, p.name, p.price_cents, p.stock FROM cart_items c
               JOIN products p ON p.id = c.product_id WHERE c.user_id = ?""",
            (user["id"],),
        ).fetchall()
        if not lines:
            raise ApiError(400, "empty_cart", "Your cart is empty.")
        short = [{"product_id": l["product_id"], "name": l["name"], "requested": l["qty"], "available": l["stock"]}
                 for l in lines if l["qty"] > l["stock"]]
        if short:
            raise ApiError(409, "insufficient_stock", "Some items are no longer in stock.", {"items": short})
        promo = None
        if body.promo_code:
            promo = find_promo(conn, body.promo_code)
            if promo is None:
                raise ApiError(422, "invalid_promo", "This promo code is not valid.")
        subtotal = sum(l["price_cents"] * l["qty"] for l in lines)
        discount = subtotal * promo["percent_off"] // 100 if promo else 0
        cur = conn.execute(
            """INSERT INTO orders (user_id, subtotal_cents, discount_cents, total_cents, promo_code, idempotency_key)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (user["id"], subtotal, discount, subtotal - discount, promo["code"] if promo else None, idempotency_key),
        )
        order_id = cur.lastrowid
        for l in lines:
            conn.execute("UPDATE products SET stock = stock - ? WHERE id = ?", (l["qty"], l["product_id"]))
            conn.execute(
                "INSERT INTO order_items (order_id, product_id, name, price_cents, qty) VALUES (?, ?, ?, ?, ?)",
                (order_id, l["product_id"], l["name"], l["price_cents"], l["qty"]),
            )
        conn.execute("DELETE FROM cart_items WHERE user_id = ?", (user["id"],))
        order = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
        return order_json(conn, order)


@app.get("/api/orders")
def list_orders(user=Depends(current_user), conn: sqlite3.Connection = Depends(get_conn)):
    rows = conn.execute("SELECT * FROM orders WHERE user_id = ? ORDER BY id DESC", (user["id"],)).fetchall()
    return {"items": [order_json(conn, r) for r in rows]}


@app.get("/api/orders/{order_id}")
def get_order(order_id: int, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_conn)):
    row = conn.execute("SELECT * FROM orders WHERE id = ? AND user_id = ?", (order_id, user["id"])).fetchone()
    if row is None:  # someone else's order looks the same as a missing one
        raise ApiError(404, "not_found", "Order not found.")
    return order_json(conn, row)


# ---------------------------------------------------------------- test data API

def require_test_api(x_test_token: str | None = Header(default=None)):
    expected = os.environ.get("SHOPLITE_TEST_TOKEN", "")
    if os.environ.get("SHOPLITE_TEST_API") != "1" or not expected:
        raise ApiError(404, "not_found", "Not found.")
    if not x_test_token or not hmac.compare_digest(x_test_token, expected):
        raise ApiError(403, "forbidden", "Bad test token.")


class TestProductIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    category: str = Field(min_length=1, max_length=40)
    price_cents: int = Field(gt=0)
    stock: int = Field(ge=0)
    description: str = ""
    listed: bool = False  # hidden from the catalog so it cannot change other tests' search results


class TestPromoIn(BaseModel):
    code: str = Field(min_length=3, max_length=40)
    percent_off: int = Field(ge=1, le=90)


@app.post("/api/test/reset", dependencies=[Depends(require_test_api)])
def test_reset():
    db.reset()
    return {"status": "reset"}


@app.post("/api/test/products", status_code=201, dependencies=[Depends(require_test_api)])
def test_create_product(body: TestProductIn, conn: sqlite3.Connection = Depends(get_conn)):
    sku = "T-" + secrets.token_hex(6).upper()
    cur = conn.execute(
        "INSERT INTO products (sku, name, category, price_cents, stock, description, listed) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (sku, body.name, body.category, body.price_cents, body.stock, body.description, int(body.listed)),
    )
    return product_json(conn.execute("SELECT * FROM products WHERE id = ?", (cur.lastrowid,)).fetchone())


@app.post("/api/test/promos", status_code=201, dependencies=[Depends(require_test_api)])
def test_create_promo(body: TestPromoIn, conn: sqlite3.Connection = Depends(get_conn)):
    code = body.code.strip().upper()
    conn.execute(
        "INSERT INTO promo_codes (code, percent_off) VALUES (?, ?) ON CONFLICT (code) DO UPDATE SET percent_off = excluded.percent_off, active = 1",
        (code, body.percent_off),
    )
    return {"code": code, "percent_off": body.percent_off}


# ---------------------------------------------------------------- pages

def page(request: Request, name: str, title: str, user, **extra):
    return templates.TemplateResponse(request, name, {"title": title, "user": user, **extra})


@app.get("/")
def catalog_page(request: Request, user=Depends(optional_user)):
    return page(request, "catalog.html", "Shop", user)


@app.get("/login")
def login_page(request: Request, user=Depends(optional_user)):
    return page(request, "login.html", "Log in", user)


@app.get("/register")
def register_page(request: Request, user=Depends(optional_user)):
    return page(request, "register.html", "Create account", user)


@app.get("/product/{product_id}")
def product_page(request: Request, product_id: int, user=Depends(optional_user)):
    return page(request, "product.html", "Product", user, product_id=product_id)


def login_redirect(path: str) -> RedirectResponse:
    return RedirectResponse(f"/login?next={path}", status_code=303)


@app.get("/cart")
def cart_page(request: Request, user=Depends(optional_user)):
    if user is None:
        return login_redirect("/cart")
    return page(request, "cart.html", "Your cart", user)


@app.get("/orders")
def orders_page(request: Request, user=Depends(optional_user)):
    if user is None:
        return login_redirect("/orders")
    return page(request, "orders.html", "Your orders", user)


@app.get("/orders/{order_id}")
def order_page(request: Request, order_id: int, user=Depends(optional_user)):
    if user is None:
        return login_redirect(f"/orders/{order_id}")
    return page(request, "order.html", "Order", user, order_id=order_id)
