"""Hybrid tests: set up data through the API (fast and exact), act in the
browser like a shopper, then check the result through the API as well."""
import re

import pytest
from playwright.sync_api import expect

from framework.api import ShopApi
from framework.pages import CartPage, OrderPage, OrdersPage, ProductPage


@pytest.fixture
def shopper_api(base_url, user):
    client = ShopApi(base_url)
    client.login(user.email, user.password)
    return client


def test_add_from_the_product_page(logged_in_page, factory, shopper_api):
    item = factory.product(price_cents=4500, stock=10)
    product = ProductPage(logged_in_page).open_product(item.id)
    product.add_to_cart(qty=3)
    expect(product.toast).to_have_text("Added to cart")
    expect(product.cart_count).to_have_text("3")
    assert shopper_api.cart().json()["items"][0]["qty"] == 3


def test_cannot_add_more_than_the_stock(logged_in_page, factory):
    item = factory.product(stock=2)
    product = ProductPage(logged_in_page).open_product(item.id)
    product.add_to_cart(qty=5)
    expect(product.error).to_have_text("Only 2 left.")
    expect(product.cart_count).to_have_text("0")


def test_sold_out_product_cannot_be_added(logged_in_page, factory):
    item = factory.product(stock=0)
    product = ProductPage(logged_in_page).open_product(item.id)
    expect(product.stock).to_have_text("Out of stock")
    expect(product.add_button).to_be_disabled()


def test_change_quantity_and_remove(logged_in_page, factory, shopper_api):
    a = factory.product(price_cents=1000, stock=10)
    b = factory.product(price_cents=250, stock=10)
    shopper_api.set_qty(a.id, 1)
    shopper_api.set_qty(b.id, 2)

    cart = CartPage(logged_in_page).open()
    expect(cart.rows).to_have_count(2)
    expect(cart.subtotal).to_have_text("$15.00")

    cart.set_quantity(a.name, 3)
    expect(cart.subtotal).to_have_text("$35.00")
    expect(cart.cart_count).to_have_text("5")

    cart.remove(b.name)
    expect(cart.subtotal).to_have_text("$30.00")
    assert [i["product_id"] for i in shopper_api.cart().json()["items"]] == [a.id]


def test_empty_cart(logged_in_page):
    cart = CartPage(logged_in_page).open()
    expect(cart.empty_message).to_be_visible()
    expect(cart.place_order_button).to_be_hidden()


def test_valid_promo_code_lowers_the_total(logged_in_page, factory, shopper_api):
    item = factory.product(price_cents=2000, stock=5)
    shopper_api.set_qty(item.id, 1)
    cart = CartPage(logged_in_page).open().apply_promo("welcome10")
    expect(cart.toast).to_have_text("Promo WELCOME10 applied")
    expect(cart.discount).to_have_text("$2.00")
    expect(cart.total).to_have_text("$18.00")


def test_invalid_promo_code_shows_an_error(logged_in_page, factory, shopper_api):
    item = factory.product(price_cents=2000, stock=5)
    shopper_api.set_qty(item.id, 1)
    cart = CartPage(logged_in_page).open().apply_promo("FAKE50")
    expect(cart.promo_error).to_have_text("This promo code is not valid.")
    expect(cart.total).to_have_text("$20.00")


@pytest.mark.smoke
def test_checkout_end_to_end(logged_in_page, factory, shopper_api, admin_api):
    item = factory.product(price_cents=3000, stock=4)
    code = factory.promo(percent_off=50)
    shopper_api.set_qty(item.id, 2)

    cart = CartPage(logged_in_page).open().apply_promo(code)
    expect(cart.total).to_have_text("$30.00")
    cart.place_order()

    logged_in_page.wait_for_url(re.compile(r"/orders/\d+\?placed=1$"))
    order = OrderPage(logged_in_page).wait_until_ready()
    expect(order.confirmation).to_be_visible()
    expect(order.items).to_have_text([f"2 × {item.name} — $60.00"])
    expect(order.discount).to_have_text("$30.00")
    expect(order.total).to_have_text("$30.00")
    expect(order.cart_count).to_have_text("0")

    # The back end agrees with what the page showed.
    order_id = int(re.search(r"/orders/(\d+)", logged_in_page.url).group(1))
    saved = shopper_api.order(order_id).json()
    assert (saved["total_cents"], saved["promo_code"]) == (3000, code)
    assert admin_api.product(item.id).json()["stock"] == 2


def test_checkout_when_stock_ran_out_meanwhile(logged_in_page, factory, shopper_api, base_url):
    item = factory.product(stock=1)
    shopper_api.set_qty(item.id, 1)
    cart = CartPage(logged_in_page).open()

    # Someone else buys the last unit while our shopper is looking at the cart.
    rival = factory.user()
    rival_api = ShopApi(base_url)
    rival_api.login(rival.email, rival.password)
    rival_api.set_qty(item.id, 1)
    assert rival_api.place_order().status_code == 201

    cart.place_order()
    expect(cart.checkout_error).to_have_text(f"Not enough stock: {item.name} (0 left).")
    expect(cart.place_order_button).to_be_enabled()


def test_double_click_on_place_order_makes_one_order(logged_in_page, factory, shopper_api):
    item = factory.product(stock=5)
    shopper_api.set_qty(item.id, 1)
    cart = CartPage(logged_in_page).open()
    cart.place_order_button.dblclick()
    logged_in_page.wait_for_url(re.compile(r"/orders/\d+"))
    assert len(shopper_api.orders().json()["items"]) == 1


def test_order_history_page(logged_in_page, factory, shopper_api):
    for price in (1000, 2500):
        item = factory.product(price_cents=price, stock=5)
        shopper_api.set_qty(item.id, 1)
        shopper_api.place_order()
    orders = OrdersPage(logged_in_page).open()
    expect(orders.rows).to_have_count(2)
    expect(orders.rows.first).to_contain_text("$25.00")  # newest first


def test_someone_elses_order_is_not_shown(logged_in_page, factory, base_url):
    other = factory.user()
    other_api = ShopApi(base_url)
    other_api.login(other.email, other.password)
    item = factory.product(stock=5)
    other_api.set_qty(item.id, 1)
    order_id = other_api.place_order().json()["id"]

    logged_in_page.goto(f"/orders/{order_id}")
    order = OrderPage(logged_in_page).wait_until_ready()
    expect(order.title).to_have_text("Order not found")
