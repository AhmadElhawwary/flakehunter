"""A thin API client. It returns raw responses so tests decide what is correct,
and keeps a short log of calls that is attached to the report when a test fails."""
from collections import deque
from dataclasses import dataclass

import requests


@dataclass
class CallRecord:
    method: str
    path: str
    status: int | None
    elapsed_ms: float
    response_snippet: str

    def __str__(self) -> str:
        return f"{self.method} {self.path} -> {self.status} in {self.elapsed_ms:.0f} ms  {self.response_snippet}"


class ShopApi:
    def __init__(self, base_url: str, token: str | None = None, test_token: str | None = None, timeout: float = 10):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.session = requests.Session()
        self.token = token
        self.test_token = test_token
        self.calls: deque[CallRecord] = deque(maxlen=25)

    # ------------------------------------------------------------ plumbing

    def request(self, method: str, path: str, **kwargs) -> requests.Response:
        headers = kwargs.pop("headers", {}) or {}
        if self.token:
            headers.setdefault("Authorization", f"Bearer {self.token}")
        if self.test_token and path.startswith("/api/test/"):
            headers.setdefault("X-Test-Token", self.test_token)
        try:
            resp = self.session.request(method, self.base_url + path, headers=headers, timeout=self.timeout, **kwargs)
        except requests.RequestException as exc:
            self.calls.append(CallRecord(method, path, None, 0, f"{type(exc).__name__}: {exc}"))
            raise
        self.calls.append(CallRecord(method, path, resp.status_code, resp.elapsed.total_seconds() * 1000, resp.text[:300]))
        return resp

    def get(self, path, **kw): return self.request("GET", path, **kw)
    def post(self, path, **kw): return self.request("POST", path, **kw)
    def put(self, path, **kw): return self.request("PUT", path, **kw)
    def delete(self, path, **kw): return self.request("DELETE", path, **kw)

    def as_user(self, token: str) -> "ShopApi":
        return ShopApi(self.base_url, token=token, timeout=self.timeout)

    # ------------------------------------------------------------ endpoints

    def health(self): return self.get("/healthz")

    def register(self, email: str, name: str, password: str):
        return self.post("/api/auth/register", json={"email": email, "name": name, "password": password})

    def login(self, email: str, password: str):
        resp = self.post("/api/auth/login", json={"email": email, "password": password})
        if resp.status_code == 200:
            self.token = resp.json()["token"]
        return resp

    def logout(self): return self.post("/api/auth/logout")
    def me(self): return self.get("/api/me")

    def products(self, **params): return self.get("/api/products", params=params)
    def product(self, product_id: int): return self.get(f"/api/products/{product_id}")
    def categories(self): return self.get("/api/categories")
    def recommendations(self, product_id: int): return self.get("/api/recommendations", params={"product_id": product_id})

    def cart(self): return self.get("/api/cart")
    def set_qty(self, product_id: int, qty: int): return self.put(f"/api/cart/items/{product_id}", json={"qty": qty})
    def remove(self, product_id: int): return self.delete(f"/api/cart/items/{product_id}")
    def promo(self, code: str): return self.get(f"/api/promo/{code}")

    def place_order(self, promo_code: str | None = None, idempotency_key: str | None = None):
        headers = {"Idempotency-Key": idempotency_key} if idempotency_key else {}
        return self.post("/api/orders", json={"promo_code": promo_code}, headers=headers)

    def orders(self): return self.get("/api/orders")
    def order(self, order_id: int): return self.get(f"/api/orders/{order_id}")

    # ------------------------------------------------------------ test data hooks (need SHOPLITE_TEST_API=1)

    def reset(self): return self.post("/api/test/reset")

    def create_product(self, **fields): return self.post("/api/test/products", json=fields)

    def create_promo(self, code: str, percent_off: int):
        return self.post("/api/test/promos", json={"code": code, "percent_off": percent_off})
