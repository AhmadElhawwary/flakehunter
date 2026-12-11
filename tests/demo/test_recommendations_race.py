"""The flaky-test demo. It runs on its own (the flake-demo CI job) with
CHAOS_MAX_DELAY_MS set, so the recommendations API answers after a random delay.

Both tests check the same thing: the keyboard's page recommends the one other
"Peripherals" product. The first reads the page after a fixed sleep, so it
passes or fails depending on how long the API took: a classic flaky test. The
second uses Playwright's auto-retrying assertion, which waits for the condition
instead of for a fixed time, so it passes every time.

FlakeHunter should report the first as flaky and the second as stable."""
import pytest
from playwright.sync_api import expect

from framework.pages import ProductPage

pytestmark = pytest.mark.flaky_demo


@pytest.fixture
def keyboard_id(admin_api) -> int:
    return admin_api.products(q="KB-001").json()["items"][0]["id"]


def test_recommendations_naive_sleep(page, keyboard_id):
    product = ProductPage(page).open_product(keyboard_id)
    page.wait_for_timeout(300)                     # "300 ms should be enough"
    assert product.recommendations.count() == 1    # reads once, right now


def test_recommendations_auto_wait(page, keyboard_id):
    product = ProductPage(page).open_product(keyboard_id)
    expect(product.recommendations).to_have_count(1)  # retries until true, up to 5 s
