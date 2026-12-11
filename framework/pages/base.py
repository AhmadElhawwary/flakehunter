"""Page objects hold locators and user actions. Assertions stay in the tests,
and locators prefer what a user sees (roles, labels, text) over CSS."""
from urllib.parse import urlparse

from playwright.sync_api import Locator, Page, expect


class BasePage:
    path = "/"

    def __init__(self, page: Page):
        self.page = page
        self.cart_count: Locator = page.get_by_test_id("cart-count")
        self.user_name: Locator = page.get_by_test_id("user-name")
        self.toast: Locator = page.get_by_role("status")
        self.main_nav: Locator = page.get_by_role("navigation", name="Main")

    def open(self, path: str | None = None):
        self.page.goto(path or self.path)
        self.wait_until_ready()
        return self

    def wait_until_ready(self):
        # app.js sets data-ready once the page's first API calls have finished.
        expect(self.page.locator("body")).to_have_attribute("data-ready", "true")
        return self

    def wait_for_path(self, path: str):
        """Wait until the address has this path. Compares the path only, because
        pages may add a query string (the catalog writes its filters into it)."""
        self.page.wait_for_url(lambda url: urlparse(url).path == path)
        return self

    def log_out(self):
        with self.page.expect_response("**/api/auth/logout"):
            self.page.get_by_role("button", name="Log out").click()
        expect(self.page.get_by_role("link", name="Log in")).to_be_visible()
        return self
