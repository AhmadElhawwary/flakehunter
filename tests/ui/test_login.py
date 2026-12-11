import re
from urllib.parse import urlparse

import pytest
from playwright.sync_api import expect

from framework.data import unique
from framework.pages import CatalogPage, LoginPage, RegisterPage


@pytest.mark.smoke
def test_log_in_through_the_form(page, user):
    login = LoginPage(page).open()
    login.log_in(user.email, user.password).wait_for_path("/")
    expect(login.user_name).to_have_text(user.name)
    expect(page.get_by_role("link", name="Orders")).to_be_visible()


def test_wrong_password_shows_an_error_and_stays_on_the_page(page, user):
    login = LoginPage(page).open()
    login.log_in(user.email, "not-the-password")
    expect(login.error).to_have_text("Email or password is wrong.")
    expect(page).to_have_url(re.compile(r"/login$"))
    expect(login.user_name).to_have_count(0)


def test_protected_page_sends_you_to_login_and_back(page, user):
    page.goto("/orders")
    expect(page).to_have_url(re.compile(r"/login\?next=/orders$"))
    LoginPage(page).wait_until_ready().log_in(user.email, user.password).wait_for_path("/orders")
    expect(page.get_by_role("heading", name="Your orders")).to_be_visible()


def test_login_does_not_redirect_to_other_sites(page, user, base_url):
    page.goto("/login?next=//evil.example/steal")
    LoginPage(page).wait_until_ready().log_in(user.email, user.password).wait_for_path("/")
    # Compare host and path only: the catalog may already have added its filters to the query.
    assert urlparse(page.url).netloc == urlparse(base_url).netloc  # still this site, not evil.example


def test_register_a_new_account(page):
    email = unique("ui") + "@example.test"
    RegisterPage(page).open().register("Layla", email, "a-strong-password").wait_for_path("/")
    expect(CatalogPage(page).user_name).to_have_text("Layla")


@pytest.mark.parametrize("email, password, message", [
    ("not-an-email", "a-strong-password", "Please enter a valid email address."),
    ("ok@example.test", "short", "Password must be at least 8 characters."),
], ids=["bad email", "short password"])
def test_register_shows_field_errors(page, email, password, message):
    form = RegisterPage(page).open().register("Sam", email, password)
    expect(form.error).to_have_text(message)


def test_log_out(logged_in_page, user):
    catalog = CatalogPage(logged_in_page).open()
    expect(catalog.user_name).to_have_text(user.name)
    catalog.log_out()
    expect(logged_in_page.get_by_role("link", name="Log in")).to_be_visible()
    expect(catalog.user_name).to_have_count(0)
