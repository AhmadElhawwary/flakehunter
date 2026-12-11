import pytest

from framework.api import ShopApi, assert_error, assert_status
from framework.api.models import Cart


def cart_of(resp) -> Cart:
    return Cart.model_validate(assert_status(resp, 200).json())


def test_new_user_has_an_empty_cart(user_api):
    cart = cart_of(user_api.cart())
    assert cart.items == [] and cart.subtotal_cents == 0 and cart.item_count == 0


@pytest.mark.smoke
def test_add_change_and_remove_items(user_api, factory):
    a = factory.product(price_cents=1250, stock=10)
    b = factory.product(price_cents=300, stock=10)

    cart = cart_of(user_api.set_qty(a.id, 2))
    assert cart.subtotal_cents == 2500

    cart = cart_of(user_api.set_qty(b.id, 3))
    assert cart.item_count == 5 and cart.subtotal_cents == 2500 + 900

    cart = cart_of(user_api.set_qty(a.id, 1))  # PUT sets the quantity, it does not add to it
    assert cart.subtotal_cents == 1250 + 900

    cart = cart_of(user_api.remove(b.id))
    assert [i.product_id for i in cart.items] == [a.id]

    cart = cart_of(user_api.set_qty(a.id, 0))  # zero also removes
    assert cart.items == []


def test_cannot_add_more_than_the_stock(user_api, factory):
    item = factory.product(stock=2)
    err = assert_error(user_api.set_qty(item.id, 3), 409, "insufficient_stock")
    assert err.error.details == {"product_id": item.id, "available": 2}


@pytest.mark.parametrize("qty", [-1, 100])
def test_quantity_limits(user_api, factory, qty):
    item = factory.product(stock=200)
    assert_error(user_api.set_qty(item.id, qty), 422, "validation_error")


def test_unknown_product_cannot_be_added(user_api):
    assert_error(user_api.set_qty(999_999, 1), 404, "not_found")


def test_carts_are_private(base_url, factory, user_api):
    item = factory.product()
    cart_of(user_api.set_qty(item.id, 1))
    other = factory.user()
    other_api = ShopApi(base_url)
    other_api.login(other.email, other.password)
    assert cart_of(other_api.cart()).items == []


@pytest.mark.parametrize("code, percent", [("WELCOME10", 10), ("welcome10", 10), ("HALFOFF", 50)])
def test_promo_codes(api, code, percent):
    body = assert_status(api.promo(code), 200).json()
    assert body == {"code": code.upper(), "percent_off": percent}


def test_unknown_promo_code(api):
    assert_error(api.promo("NOPE"), 404, "invalid_promo")
