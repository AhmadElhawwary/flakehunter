"""Assertions that print the response body when they fail, so a red test explains itself."""
import requests

from .models import ErrorBody


def assert_status(resp: requests.Response, expected: int) -> requests.Response:
    assert resp.status_code == expected, (
        f"{resp.request.method} {resp.request.path_url}: expected HTTP {expected}, got {resp.status_code}\n"
        f"body: {resp.text[:500]}"
    )
    return resp


def assert_error(resp: requests.Response, status: int, code: str) -> ErrorBody:
    assert_status(resp, status)
    body = ErrorBody.model_validate(resp.json())
    assert body.error.code == code, f"expected error code {code!r}, got {body.error.code!r}: {body.error.message}"
    return body
