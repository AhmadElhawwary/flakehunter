"""Shared fixtures for the whole suite.

The app can be started for you (--start-app) or you can point the suite at a
running copy with SHOPLITE_BASE_URL. Either way the controller process resets
the data once before any worker starts, and every test then creates the data
it needs through the API.
"""
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest
import requests

from framework.api import ShopApi
from framework.data import DataFactory

pytest_plugins = ("flakehunter.plugin",)

ROOT = Path(__file__).parent
DEFAULT_URL = "http://127.0.0.1:8000"
DEFAULT_TEST_TOKEN = "local-test-token"


def pytest_addoption(parser):
    group = parser.getgroup("shoplite")
    group.addoption("--start-app", action="store_true",
                    help="start ShopLite on a free port with a fresh database for this run")


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _wait_healthy(url: str, seconds: float = 20) -> None:
    deadline = time.time() + seconds
    while time.time() < deadline:
        try:
            if requests.get(url + "/healthz", timeout=1).status_code == 200:
                return
        except requests.RequestException:
            pass
        time.sleep(0.2)
    raise RuntimeError(f"ShopLite did not become healthy at {url}")


def pytest_configure(config):
    if hasattr(config, "workerinput"):
        return  # xdist workers inherit SHOPLITE_BASE_URL from the controller's environment
    os.environ.setdefault("SHOPLITE_TEST_TOKEN", DEFAULT_TEST_TOKEN)
    if config.getoption("start_app") and "SHOPLITE_BASE_URL" not in os.environ:
        port = _free_port()
        workdir = tempfile.mkdtemp(prefix="shoplite-")
        env = dict(os.environ, SHOPLITE_DB=os.path.join(workdir, "shop.db"), SHOPLITE_TEST_API="1")
        log = open(os.path.join(workdir, "server.log"), "w")
        proc = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "shoplite.main:app", "--host", "127.0.0.1", "--port", str(port),
             "--log-level", "warning"],
            cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT,
        )
        config._shoplite_proc, config._shoplite_log = proc, log
        url = f"http://127.0.0.1:{port}"
        _wait_healthy(url)
        os.environ["SHOPLITE_BASE_URL"] = url
    url = os.environ.get("SHOPLITE_BASE_URL", DEFAULT_URL)
    try:  # start every run from the same catalog
        requests.post(url + "/api/test/reset", headers={"X-Test-Token": os.environ["SHOPLITE_TEST_TOKEN"]}, timeout=5)
    except requests.RequestException:
        pass  # API tests will fail with a clear message from the admin_api fixture


def pytest_unconfigure(config):
    proc = getattr(config, "_shoplite_proc", None)
    if proc:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
        config._shoplite_log.close()


def pytest_collection_modifyitems(config, items):
    for item in items:
        try:  # look at the path inside the project only, not the folders above it
            parts = Path(str(item.fspath)).relative_to(config.rootpath).parts
        except ValueError:
            parts = ()
        if "api" in parts:
            item.add_marker(pytest.mark.api)
        if "ui" in parts or "demo" in parts:
            item.add_marker(pytest.mark.ui)


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    """When a test fails, attach the last API calls it made, so the report shows
    what the server said without rerunning anything."""
    outcome = yield
    report = outcome.get_result()
    if report.failed and hasattr(item, "funcargs"):
        lines = []
        for name, value in item.funcargs.items():
            if isinstance(value, ShopApi) and value.calls:
                lines.append(f"[{name}]")
                lines += [f"  {c}" for c in value.calls]
        if lines:
            report.sections.append(("API calls", "\n".join(lines)))


# ---------------------------------------------------------------- fixtures

@pytest.fixture(scope="session")
def base_url() -> str:
    """Overrides pytest-base-url, so page.goto("/cart") goes to the app under test."""
    return os.environ.get("SHOPLITE_BASE_URL", DEFAULT_URL)


@pytest.fixture(scope="session")
def admin_api(base_url) -> ShopApi:
    api = ShopApi(base_url, test_token=os.environ.get("SHOPLITE_TEST_TOKEN", DEFAULT_TEST_TOKEN))
    try:
        api.health()
    except requests.RequestException:
        pytest.exit(f"ShopLite is not reachable at {base_url}. Start it, or run pytest with --start-app.", 2)
    return api


@pytest.fixture(scope="session")
def factory(admin_api) -> DataFactory:
    return DataFactory(admin_api)


@pytest.fixture
def api(base_url) -> ShopApi:
    """A client with no login."""
    return ShopApi(base_url)


@pytest.fixture
def user(factory):
    return factory.user()


@pytest.fixture
def user_api(base_url, user) -> ShopApi:
    client = ShopApi(base_url)
    assert client.login(user.email, user.password).status_code == 200
    return client


@pytest.fixture
def logged_in_page(page, context, base_url, user):
    """A browser page that is already logged in. Logging in through the API
    (context.request shares cookies with the browser) saves about a second per
    test compared with filling the login form, and the login form keeps its
    own dedicated tests."""
    resp = context.request.post(f"{base_url}/api/auth/login", data={"email": user.email, "password": user.password})
    assert resp.ok, f"API login failed: {resp.status} {resp.text()}"
    return page
