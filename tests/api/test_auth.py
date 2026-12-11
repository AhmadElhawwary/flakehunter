import pytest

from framework.api import assert_error, assert_status
from framework.api.models import LoginResult, User
from framework.data import unique


@pytest.mark.smoke
def test_register_then_log_in(api):
    email = unique("new") + "@example.test"
    created = User.model_validate(assert_status(api.register(email, "Mona", "a-good-password"), 201).json())
    assert created.email == email

    login = LoginResult.model_validate(assert_status(api.login(email, "a-good-password"), 200).json())
    assert login.user.id == created.id
    assert User.model_validate(assert_status(api.me(), 200).json()).email == email


def test_email_is_case_insensitive(api):
    email = unique("Case") + "@Example.TEST"
    assert_status(api.register(email, "Case", "a-good-password"), 201)
    assert_status(api.login(email.lower(), "a-good-password"), 200)


def test_duplicate_email_is_rejected(api, user):
    assert_error(api.register(user.email, "Someone else", "another-password"), 409, "email_taken")


@pytest.mark.parametrize(
    "field, value",
    [("email", "not-an-email"), ("password", "short"), ("name", "")],
    ids=["bad email", "short password", "empty name"],
)
def test_register_validation(api, field, value):
    body = {"email": unique("v") + "@example.test", "name": "Valid", "password": "long-enough-1"}
    body[field] = value
    err = assert_error(api.register(**body), 422, "validation_error")
    assert field in err.error.details["fields"]


@pytest.mark.parametrize("password", ["wrong-password", ""])
def test_wrong_password_is_rejected(api, user, password):
    err = assert_error(api.login(user.email, password), 401, "invalid_credentials")
    assert "wrong" in err.error.message.lower()


def test_unknown_email_gives_the_same_error_as_a_wrong_password(api):
    # The same message for both, so the login form cannot be used to find out who has an account.
    unknown = assert_error(api.login(unique("ghost") + "@example.test", "whatever-1"), 401, "invalid_credentials")
    assert unknown.error.message == "Email or password is wrong."


def test_logout_ends_the_session(user_api):
    assert_status(user_api.logout(), 204)
    assert_error(user_api.me(), 401, "unauthorized")


@pytest.mark.parametrize("path", ["/api/me", "/api/cart", "/api/orders"])
def test_private_endpoints_need_a_login(api, path):
    assert_error(api.get(path), 401, "unauthorized")


def test_made_up_token_is_rejected(api):
    api.token = "not-a-real-token-but-long-enough"
    assert_error(api.me(), 401, "unauthorized")
