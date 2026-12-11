from playwright.sync_api import expect

from .base import BasePage


class CatalogPage(BasePage):
    path = "/"

    def __init__(self, page):
        super().__init__(page)
        self.search_box = page.get_by_role("searchbox", name="Search")
        self.category = page.get_by_label("Category")
        self.sort_by = page.get_by_label("Sort by")
        self.apply = page.get_by_role("button", name="Apply")
        self.list = page.get_by_test_id("product-list")
        self.cards = page.get_by_test_id("product-card")
        self.result_count = page.get_by_test_id("result-count")
        self.no_results = page.get_by_text("No products match your search.")

    def _wait_for_list(self):
        expect(self.list).to_have_attribute("aria-busy", "false")

    def search(self, text: str):
        self.search_box.fill(text)
        self.apply.click()
        self._wait_for_list()
        return self

    def filter_category(self, category: str):
        self.category.select_option(label=category)
        self._wait_for_list()
        return self

    def sort(self, label: str):
        self.sort_by.select_option(label=label)
        self._wait_for_list()
        return self

    def product_names(self) -> list[str]:
        return self.cards.get_by_role("heading").all_inner_texts()

    def prices(self) -> list[float]:
        return [float(t.lstrip("$")) for t in self.cards.get_by_test_id("price").all_inner_texts()]

    def add_to_cart(self, product_name: str):
        self.page.get_by_role("button", name=f"Add {product_name} to cart", exact=True).click()
        return self

    def open_product(self, product_name: str):
        self.cards.get_by_role("link", name=product_name, exact=True).click()
