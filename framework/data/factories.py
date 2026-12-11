"""Test data. Every test makes its own users, products and promo codes through
the API, with names that include the xdist worker id, so tests can run in any
order and in parallel without sharing rows."""
import os
import uuid
from dataclasses import dataclass

from ..api.assertions import assert_status
from ..api.client import ShopApi
from ..api.models import Product


def unique(prefix: str) -> str:
    worker = os.environ.get("PYTEST_XDIST_WORKER", "main")
    return f"{prefix}-{worker}-{uuid.uuid4().hex[:8]}"


@dataclass
class UserData:
    id: int
    email: str
    name: str
    password: str


class DataFactory:
    def __init__(self, admin_api: ShopApi):
        self.api = admin_api

    def user(self, name: str = "Test Shopper", password: str = "correct-horse-1") -> UserData:
        email = unique("shopper") + "@example.test"
        resp = assert_status(self.api.register(email, name, password), 201)
        return UserData(id=resp.json()["id"], email=email, name=name, password=password)

    def product(self, stock: int = 5, price_cents: int = 1000, category: str = "Test items",
                name: str | None = None, listed: bool = False) -> Product:
        resp = self.api.create_product(name=name or unique("Item"), category=category,
                                       price_cents=price_cents, stock=stock, listed=listed)
        return Product.model_validate(assert_status(resp, 201).json())

    def promo(self, percent_off: int) -> str:
        code = unique("PROMO").upper().replace("-", "")
        assert_status(self.api.create_promo(code, percent_off), 201)
        return code
