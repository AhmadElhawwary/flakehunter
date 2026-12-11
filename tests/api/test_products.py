import pytest

from framework.api import assert_error, assert_status
from framework.api.models import Product, ProductPage


def page_of(resp) -> ProductPage:
    return ProductPage.model_validate(assert_status(resp, 200).json())


@pytest.mark.smoke
def test_catalog_lists_the_seeded_products(api):
    result = page_of(api.products(page_size=50))
    assert result.total == 12
    assert {p.sku for p in result.items} >= {"KB-001", "MN-005", "CB-007"}


def test_search_matches_name_description_and_sku(api):
    assert [p.name for p in page_of(api.products(q="monitor")).items] == ["27 inch Monitor", "Portable Monitor"]
    assert [p.sku for p in page_of(api.products(q="braided")).items] == ["CB-007"]
    assert [p.sku for p in page_of(api.products(q="dk-008")).items] == ["DK-008"]


def test_search_with_no_match_returns_an_empty_page(api):
    result = page_of(api.products(q="zzz-nothing"))
    assert result.items == [] and result.total == 0


def test_filter_by_category(api):
    result = page_of(api.products(category="Audio"))
    assert result.total == 3
    assert all(p.category == "Audio" for p in result.items)


@pytest.mark.parametrize("sort, key, reverse", [("price_asc", "price_cents", False),
                                                 ("price_desc", "price_cents", True),
                                                 ("name", "name", False)])
def test_sorting(api, sort, key, reverse):
    items = page_of(api.products(sort=sort, page_size=50)).items
    values = [getattr(p, key) for p in items]
    assert values == sorted(values, reverse=reverse)


def test_paging_returns_every_product_once(api):
    seen = []
    for page in (1, 2, 3):
        result = page_of(api.products(page=page, page_size=5))
        seen += [p.id for p in result.items]
    assert len(seen) == 12 and len(set(seen)) == 12


@pytest.mark.parametrize("params", [{"sort": "random"}, {"page": 0}, {"page_size": 500}])
def test_bad_query_parameters(api, params):
    assert_error(api.products(**params), 422, "validation_error")


def test_product_detail(api):
    first = page_of(api.products(q="KB-001")).items[0]
    detail = Product.model_validate(assert_status(api.product(first.id), 200).json())
    assert detail == first


def test_missing_product_is_404(api):
    assert_error(api.product(999_999), 404, "not_found")


def test_recommendations_come_from_the_same_category(api):
    keyboard = page_of(api.products(q="KB-001")).items[0]
    recs = assert_status(api.recommendations(keyboard.id), 200).json()["items"]
    assert recs and all(r["category"] == "Peripherals" and r["id"] != keyboard.id for r in recs)


def test_unlisted_test_products_stay_out_of_the_catalog(api, factory):
    hidden = factory.product(name="Hidden widget")
    assert page_of(api.products(q="Hidden widget")).total == 0
    assert_status(api.product(hidden.id), 200)  # still reachable by direct link
