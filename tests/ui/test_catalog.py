import re

import pytest
from playwright.sync_api import expect

from framework.pages import CatalogPage, ProductPage


@pytest.mark.smoke
def test_catalog_shows_all_products(page):
    catalog = CatalogPage(page).open()
    expect(catalog.cards).to_have_count(12)
    expect(catalog.result_count).to_have_text("12 products")


def test_search(page):
    catalog = CatalogPage(page).open().search("monitor")
    expect(catalog.cards).to_have_count(2)
    assert catalog.product_names() == ["27 inch Monitor", "Portable Monitor"]
    expect(page).to_have_url(re.compile(r"q=monitor"))  # the search is in the address, so it can be shared


def test_search_with_no_results(page):
    catalog = CatalogPage(page).open().search("nothing-like-this")
    expect(catalog.cards).to_have_count(0)
    expect(catalog.no_results).to_be_visible()


def test_filter_by_category(page):
    catalog = CatalogPage(page).open().filter_category("Audio")
    expect(catalog.cards).to_have_count(3)
    expect(catalog.cards.locator(".cat")).to_have_text(["Audio"] * 3)


def test_sort_by_price(page):
    catalog = CatalogPage(page).open().sort("Price: high to low")
    prices = catalog.prices()
    assert prices == sorted(prices, reverse=True)
    assert prices[0] == 249.00


def test_search_and_filter_survive_a_reload(page):
    CatalogPage(page).open().search("USB")
    page.reload()
    catalog = CatalogPage(page).wait_until_ready()
    expect(catalog.search_box).to_have_value("USB")
    # "Portable Monitor" matches too: its description says USB-C.
    assert catalog.product_names() == ["Portable Monitor", "USB Microphone", "USB-C Cable"]


def test_open_a_product(page):
    CatalogPage(page).open().open_product("Wireless Mouse")
    product = ProductPage(page)
    expect(product.name).to_have_text("Wireless Mouse")
    expect(product.price).to_have_text("$29.00")
    expect(product.stock).to_have_text(re.compile(r"In stock \(\d+\)"))


def test_add_to_cart_needs_a_login(page):
    CatalogPage(page).open().add_to_cart("Desk Mat")
    expect(page).to_have_url(re.compile(r"/login\?next="))


def test_add_to_cart_from_the_catalog(logged_in_page):
    catalog = CatalogPage(logged_in_page).open()
    expect(catalog.cart_count).to_have_text("0")
    catalog.add_to_cart("Desk Mat")
    expect(catalog.toast).to_have_text("Added to cart")
    expect(catalog.cart_count).to_have_text("1")
    catalog.add_to_cart("Desk Mat")
    expect(catalog.cart_count).to_have_text("2")
