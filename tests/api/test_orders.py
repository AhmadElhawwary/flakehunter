import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest

from framework.api import ShopApi, assert_error, assert_status
from framework.api.models import Order, OrderList, Product


@pytest.mark.smoke
def test_checkout_creates_an_order_and_takes_the_stock(user_api, factory, admin_api):
    item = factory.product(price_cents=2000, stock=5)
    assert_status(user_api.set_qty(item.id, 2), 200)

    order = Order.model_validate(assert_status(user_api.place_order(), 201).json())
    assert order.subtotal_cents == order.total_cents == 4000
    assert [(i.product_id, i.qty) for i in order.items] == [(item.id, 2)]

    assert user_api.cart().json()["items"] == []  # the cart is emptied
    assert Product.model_validate(admin_api.product(item.id).json()).stock == 3


def test_promo_discount_is_applied_and_rounded_down(user_api, factory):
    item = factory.product(price_cents=999, stock=5)
    code = factory.promo(percent_off=15)
    user_api.set_qty(item.id, 1)
    order = Order.model_validate(assert_status(user_api.place_order(promo_code=code), 201).json())
    assert order.discount_cents == 149  # 15% of 999 = 149.85, rounded down
    assert order.total_cents == 850
    assert order.promo_code == code


def test_invalid_promo_blocks_the_order_and_keeps_the_cart(user_api, factory):
    item = factory.product(stock=5)
    user_api.set_qty(item.id, 1)
    assert_error(user_api.place_order(promo_code="NOT-REAL"), 422, "invalid_promo")
    assert len(user_api.cart().json()["items"]) == 1


def test_empty_cart_cannot_be_ordered(user_api):
    assert_error(user_api.place_order(), 400, "empty_cart")


def test_out_of_stock_at_checkout(base_url, factory):
    """Two shoppers put the last unit in their carts. The first one to pay gets it."""
    item = factory.product(stock=1)
    first, second = factory.user(), factory.user()
    apis = []
    for u in (first, second):
        client = ShopApi(base_url)
        client.login(u.email, u.password)
        assert_status(client.set_qty(item.id, 1), 200)
        apis.append(client)

    assert_status(apis[0].place_order(), 201)
    err = assert_error(apis[1].place_order(), 409, "insufficient_stock")
    assert err.error.details["items"] == [{"product_id": item.id, "name": item.name, "requested": 1, "available": 0}]


def test_parallel_checkouts_never_oversell(base_url, factory, admin_api):
    """Ten shoppers try to buy 3 units at the same moment. Exactly 3 orders may succeed."""
    stock = 3
    item = factory.product(stock=stock)
    clients = []
    for _ in range(10):
        u = factory.user()
        c = ShopApi(base_url)
        c.login(u.email, u.password)
        assert_status(c.set_qty(item.id, 1), 200)
        clients.append(c)

    with ThreadPoolExecutor(max_workers=10) as pool:
        statuses = sorted(pool.map(lambda c: c.place_order().status_code, clients))

    assert statuses.count(201) == stock
    assert statuses.count(409) == len(clients) - stock
    assert admin_api.product(item.id).json()["stock"] == 0


def test_same_idempotency_key_returns_the_same_order(user_api, factory, admin_api):
    item = factory.product(stock=5)
    user_api.set_qty(item.id, 1)
    key = str(uuid.uuid4())
    first = assert_status(user_api.place_order(idempotency_key=key), 201).json()
    again = assert_status(user_api.place_order(idempotency_key=key), 200).json()
    assert again == first
    assert len(user_api.orders().json()["items"]) == 1
    assert admin_api.product(item.id).json()["stock"] == 4  # charged once


def test_order_history_is_newest_first(user_api, factory):
    ids = []
    for _ in range(3):
        item = factory.product(stock=5)
        user_api.set_qty(item.id, 1)
        ids.append(assert_status(user_api.place_order(), 201).json()["id"])
    history = OrderList.model_validate(assert_status(user_api.orders(), 200).json())
    assert [o.id for o in history.items] == list(reversed(ids))


def test_users_cannot_see_each_others_orders(base_url, user_api, factory):
    item = factory.product(stock=5)
    user_api.set_qty(item.id, 1)
    order_id = assert_status(user_api.place_order(), 201).json()["id"]

    stranger = factory.user()
    other = ShopApi(base_url)
    other.login(stranger.email, stranger.password)
    assert_error(other.order(order_id), 404, "not_found")  # 404, not 403: it does not confirm the order exists
    assert_status(user_api.order(order_id), 200)


def test_test_data_api_needs_the_token(api):
    assert_error(api.post("/api/test/reset", headers={"X-Test-Token": "wrong"}), 403, "forbidden")
