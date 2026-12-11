from .base import BasePage


class OrdersPage(BasePage):
    path = "/orders"

    def __init__(self, page):
        super().__init__(page)
        self.rows = page.get_by_test_id("order-row")
        self.empty_message = page.get_by_text("You have no orders yet.")


class OrderPage(BasePage):
    def __init__(self, page):
        super().__init__(page)
        self.title = page.get_by_role("heading", level=1)
        self.confirmation = page.get_by_text("Thank you! Your order is confirmed.")
        self.items = page.get_by_test_id("order-items").get_by_role("listitem")
        self.subtotal = page.get_by_test_id("order-subtotal")
        self.discount = page.get_by_test_id("order-discount")
        self.total = page.get_by_test_id("order-total")
