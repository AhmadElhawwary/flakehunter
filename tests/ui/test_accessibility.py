"""Light accessibility checks that need no extra tools: every form field has a
label, and errors are announced to screen readers."""
import pytest
from playwright.sync_api import expect


@pytest.mark.parametrize("path", ["/", "/login", "/register"])
def test_every_field_has_a_label(page, path):
    page.goto(path)
    expect(page.locator("body")).to_have_attribute("data-ready", "true")
    unlabeled = page.locator("input, select").evaluate_all(
        """els => els.filter(e => !(e.labels && e.labels.length) && !e.getAttribute('aria-label'))
                     .map(e => e.id || e.name || e.outerHTML)"""
    )
    assert unlabeled == []


def test_login_error_is_announced(page):
    page.goto("/login")
    page.get_by_label("Email").fill("nobody@example.test")
    page.get_by_label("Password").fill("whatever-123")
    page.get_by_role("button", name="Log in").click()
    expect(page.get_by_role("alert")).to_have_text("Email or password is wrong.")
