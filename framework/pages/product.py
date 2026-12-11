from playwright.sync_api import expect

from .base import BasePage


class ProductPage(BasePage):
    def __init__(self, page):
        super().__init__(page)
        self.name = page.get_by_role("heading", level=1)
        self.price = page.get_by_test_id("product-price")
        self.stock = page.get_by_test_id("stock")
        self.quantity = page.get_by_label("Quantity")
        self.add_button = page.get_by_role("button", name="Add to cart")
        self.error = page.locator("#product-error")
        self.recommendations = page.get_by_test_id("rec-item")
        self.recs_loading = page.get_by_text("Loading recommendations…")

    def open_product(self, product_id: int):
        # The product page finishes "ready" only after recommendations load,
        # so wait for the product details instead of the ready flag.
        self.page.goto(f"/product/{product_id}")
        expect(self.page.locator("#product")).to_have_attribute("aria-busy", "false")
        return self

    def add_to_cart(self, qty: int = 1):
        self.quantity.fill(str(qty))
        self.add_button.click()
        return self
