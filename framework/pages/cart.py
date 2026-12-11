from playwright.sync_api import expect

from .base import BasePage


class CartPage(BasePage):
    path = "/cart"

    def __init__(self, page):
        super().__init__(page)
        self.rows = page.get_by_test_id("cart-row")
        self.empty_message = page.get_by_text("Your cart is empty.")
        self.promo_code = page.get_by_label("Promo code")
        self.apply_code = page.get_by_role("button", name="Apply code")
        self.promo_error = page.locator("#promo-error")
        self.subtotal = page.get_by_test_id("subtotal")
        self.discount = page.get_by_test_id("discount")
        self.total = page.get_by_test_id("total")
        self.place_order_button = page.get_by_role("button", name="Place order")
        self.checkout_error = page.locator("#checkout-error")

    def row(self, product_name: str):
        return self.rows.filter(has=self.page.get_by_role("cell", name=product_name, exact=True))

    def set_quantity(self, product_name: str, qty: int):
        box = self.page.get_by_label(f"Quantity for {product_name}", exact=True)
        box.fill(str(qty))
        box.blur()  # the cart saves on "change", which fires on blur
        return self

    def remove(self, product_name: str):
        self.page.get_by_role("button", name=f"Remove {product_name}", exact=True).click()
        expect(self.row(product_name)).to_have_count(0)
        return self

    def apply_promo(self, code: str):
        self.promo_code.fill(code)
        self.apply_code.click()
        return self

    def place_order(self):
        self.place_order_button.click()
        return self
