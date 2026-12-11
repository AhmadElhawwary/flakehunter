# FlakeHunter

A test automation framework built with **Playwright and pytest**, with a plugin that **finds flaky tests instead of letting retries hide them**.

It tests ShopLite, a small online shop included in this repository, through its API and in real browsers (Chromium and Firefox), runs in GitHub Actions, and reports which tests are flaky, how often, and why.

![CI](https://github.com/AhmadElhawwary/flakehunter/actions/workflows/ci.yml/badge.svg)

**Read the design first:** [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) explains each decision, the alternatives, the bugs the suite found, and the measured results.

## Highlights

- **100 tests:** 50 API tests, 33 browser tests run in Chromium and Firefox, and 17 tests for the plugin itself.
- **Page objects** with user-facing locators (roles, labels) and no fixed sleeps anywhere.
- **Hybrid tests:** set up through the API, act in the browser, check the result in both.
- **Isolated test data:** every test creates its own users, products and promo codes through a token-protected test API, so tests run in parallel and in any order.
- **Contract checks:** pydantic models with `extra="forbid"` fail when an API response changes shape.
- **Readable failures:** a failed test shows its last API calls; UI failures keep a Playwright trace and a screenshot.
- **FlakeHunter plugin:** records every retry, marks tests that both failed and passed as flaky, fails the build past a flaky budget, and keeps a history across CI runs with quarantine candidates.
- **A flaky-test demo** that proves it: a test with a fixed sleep failed 44 of 95 attempts over three CI runs and broke the build each time despite retries, while the same check with an auto-waiting assertion passed 60 of 60.

| Final code, three GitHub Actions runs | Result |
|---|---|
| UI suite runs (Chromium and Firefox) | 18, every test passed first time |
| Flaky tests / retries needed | 0 / 0 |
| 67 API and plugin tests | under 4 s |
| 33 UI tests in Chromium | about 8 s |

## Run it

Needs Python 3.12 or newer.

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
python -m playwright install chromium
```

Run everything (the suite starts the app on a free port with a fresh database):

```bash
pytest --start-app
```

Some useful variations:

```bash
pytest tests/api --start-app                      # API only, no browser needed
pytest tests/ui --start-app --headed --slowmo 300 # watch the browser
pytest --start-app -n auto --reruns 2             # parallel, with retries
pytest --start-app -m smoke                       # the smoke set
pytest --start-app --browser firefox              # another browser
pytest --start-app --flake-budget 0               # fail if any test was flaky
```

Reports are written to `reports/flake-report.html`, `.md` and `.json`.

To try the app yourself (or run the tests against an app you started):

```bash
# macOS / Linux
SHOPLITE_TEST_API=1 SHOPLITE_TEST_TOKEN=local-test-token uvicorn shoplite.main:app --port 8000
# Windows PowerShell
$env:SHOPLITE_TEST_API="1"; $env:SHOPLITE_TEST_TOKEN="local-test-token"; uvicorn shoplite.main:app --port 8000
```

Then open http://127.0.0.1:8000 (promo codes: `WELCOME10`, `HALFOFF`) and, in another terminal, run `pytest` without `--start-app`.

### The flaky-test demo

```bash
CHAOS_MAX_DELAY_MS=600 pytest tests/demo -m flaky_demo --start-app --count 20 --reruns 2
python -m flakehunter.report check reports/flake-report.json \
  --expect-flaky test_recommendations_naive_sleep --expect-stable test_recommendations_auto_wait
```

### History across runs

```bash
pytest --start-app --reruns 2 --flake-history history.jsonl   # run a few times
python -m flakehunter.report history history.jsonl --html reports/history.html
```

## Project layout

```
shoplite/        the app under test: FastAPI, SQLite, plain JavaScript pages
framework/       API client and contracts, page objects, test data factory
flakehunter/     the pytest plugin and report tool
tests/api        API tests          tests/ui    browser tests
tests/demo       flaky-test demo    tests/plugin  tests for the plugin
conftest.py      fixtures, app start-up, failure diagnostics
docs/            design document
```

## CI

`.github/workflows/ci.yml` runs three jobs on every push and every night:

1. **API and plugin tests** in parallel, flaky budget 0.
2. **UI tests** in Chromium and Firefox, in parallel, with 2 retries, flaky budget 1, the flaky-test history carried between runs in the Actions cache, and traces and screenshots of failures uploaded as artifacts. The Chromium job also records a timing comparison.
3. **Flaky-test demo**, which must catch the naive test and clear the fixed one.

Each job writes its FlakeHunter report into the run's summary page.
