"""Response contracts. extra="forbid" makes a test fail when the API adds,
renames or drops a field, so contract drift is caught on purpose."""
from pydantic import BaseModel, ConfigDict, Field


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class User(Strict):
    id: int
    email: str
    name: str


class LoginResult(Strict):
    token: str = Field(min_length=20)
    user: User


class Product(Strict):
    id: int
    sku: str
    name: str
    category: str
    price_cents: int = Field(gt=0)
    stock: int = Field(ge=0)
    description: str


class ProductPage(Strict):
    items: list[Product]
    total: int = Field(ge=0)
    page: int = Field(ge=1)
    page_size: int = Field(ge=1)


class CartItem(Strict):
    product_id: int
    name: str
    price_cents: int
    qty: int = Field(gt=0)
    line_total_cents: int
    in_stock: bool


class Cart(Strict):
    items: list[CartItem]
    item_count: int
    subtotal_cents: int


class OrderItem(Strict):
    product_id: int
    name: str
    price_cents: int
    qty: int


class Order(Strict):
    id: int
    created_at: str
    promo_code: str | None
    subtotal_cents: int
    discount_cents: int
    total_cents: int
    items: list[OrderItem]


class OrderList(Strict):
    items: list[Order]


class ErrorDetail(Strict):
    code: str
    message: str
    details: dict


class ErrorBody(Strict):
    error: ErrorDetail
