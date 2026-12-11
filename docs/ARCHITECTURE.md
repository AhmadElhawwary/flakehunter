# FlakeHunter: design and decisions

FlakeHunter is a test automation framework built with **Playwright and pytest**. It tests ShopLite, a small online shop that ships in the same repository, at two levels (HTTP API and real browsers), runs in parallel in GitHub Actions, and includes a pytest plugin that finds **flaky tests** instead of letting retries hide them.

This document explains how it is built, why, what the alternatives were, and what was measured.

## 1. What is in the repository

```
shoplite/            the application under test (FastAPI + SQLite + plain JavaScript pages)
framework/
  api/               API client, response contracts (pydantic), assertions with readable failures
  pages/             page objects, one per screen
  data/              test data factory: users, products, promo codes through the API
flakehunter/         the pytest plugin and its command line report tool
conftest.py          fixtures, app start-up, failure diagnostics
tests/
  api/               50 API tests: auth, catalog, cart, orders, concurrency, idempotency, access control
  ui/                33 browser tests: login, catalog, product, cart, checkout, orders, accessibility
  demo/              the deliberately flaky demo (excluded from normal runs)
  plugin/            17 tests for the plugin itself, using pytest's pytester
.github/workflows/   CI: API job, UI matrix (Chromium, Firefox), flaky-test demo
```

## 2. Why the app lives in the repository

Testing a public demo site was the other option. I chose to include the app because:

- **Determinism.** I control the data, the timing and the version. A public site can change its markup or go down, and a test that fails for that reason teaches nothing.
- **Permission.** Hammering someone else's site with parallel test runs is rude, and many sites forbid automated traffic.
- **Test hooks.** The app has a test-data API (`/api/test/*`) that is switched off unless `SHOPLITE_TEST_API=1` and protected by a token. Real teams build exactly this kind of seam, and it is what makes fast, isolated tests possible.
- **Controlled chaos.** `CHAOS_MAX_DELAY_MS` adds a random delay to one endpoint, which is how the flaky-test demo creates a real race condition on demand.

The trade-off: a framework that only ever meets a friendly app can look better than it is. ShopLite is kept realistic on purpose: cookie sessions, a JSON API with a consistent error shape, a checkout that has to be safe under concurrency, idempotency keys, ownership checks, and pages that render after asynchronous calls.

## 3. Framework layers

### API client and contracts

`framework/api/client.py` is a thin wrapper over `requests.Session`. It returns raw responses, so each test decides what is correct, and it keeps the last 25 calls in memory.

`framework/api/models.py` holds pydantic models with `extra="forbid"`. If the API adds, renames or removes a field, the contract check fails. That is deliberate: a silent change in a response is how front ends break.

`assert_status` and `assert_error` print the method, path and response body on failure. A red test should explain itself without a rerun.

### Page objects

One class per screen. Page objects hold **locators and actions**. Assertions stay in tests, so a reader sees what is being checked.

Locators follow Playwright's guidance: roles and accessible names first (`get_by_role("button", name="Place order")`), labels for fields, and `data-testid` only for repeated items such as product cards and cart rows. This has a side effect worth mentioning in interviews: if a test cannot find a button by its accessible name, a screen reader user probably cannot either.

No page object contains a fixed sleep. Every wait is on a condition: an attribute (`data-ready`, `aria-busy`), a URL, a network response, or an auto-retrying `expect`.

### Test data

Every test creates what it needs through the API (`framework/data/factories.py`): its own user, its own product with the exact price and stock it needs, its own promo code. Names include the xdist worker id and a random suffix.

- Tests can run in **any order and in parallel** without sharing rows.
- Products created for tests are **unlisted**, so they cannot change the catalog counts that the search and filter tests check.
- The controller process resets the database **once**, before any worker starts. Resetting per test would be slower and, in parallel, would delete other workers' data.

Alternatives: database fixtures loaded per test (fast but couples tests to the schema), or UI-driven setup (realistic but slow and itself a source of flakiness).

### Fast login

`logged_in_page` logs in with `context.request.post("/api/auth/login")`. The browser context shares cookies with its request context, so the page is logged in without touching the form. The login form keeps its own dedicated tests; every other UI test saves the time and the risk of going through it.

### Hybrid tests

The best UI tests here **arrange through the API, act in the browser, and assert in both**. The checkout test sets the cart up through the API, applies a promo and places the order in the browser, checks the confirmation page, and then checks the saved order and the stock through the API. If the page shows the right total but the database has the wrong one, the test still fails.

## 4. FlakeHunter, the plugin

### The problem

Retries (`pytest-rerunfailures`) keep a pipeline green when a test fails once and passes on the second try. Without them, a flaky suite blocks every merge. With them, flakiness becomes invisible until it is bad enough that retries stop helping.

### What it does

`flakehunter/plugin.py` records **every attempt** of every test:

| Status | Meaning |
|---|---|
| stable | every attempt passed |
| flaky | the same code both failed and passed (in retries, or across repeated runs) |
| failing | every attempt failed |
| skipped | skipped, xfail or xpass |

At the end of a run it writes `flake-report.json`, `.md` and `.html`, adds the Markdown to the GitHub job summary, and prints a terminal section that names each flaky test and its first error.

- **Flaky budget.** `--flake-budget N` fails the run when more than N tests were flaky, even if retries made all of them pass. The API job uses 0. The UI job uses 1. Retries buy time, the budget stops the problem from growing quietly.
- **History.** `--flake-history FILE` appends each run to a JSON lines file. In CI the file is carried between runs with the Actions cache, and a nightly run keeps it growing. `python -m flakehunter.report history` turns it into a table with a flaky-run rate per test and marks tests flaky in at least 5% of at least 5 runs as **quarantine candidates**.
- **Repeats.** With `pytest-repeat`, `test[chromium-3-20]` is grouped with the other 19 runs of the same test, so "fails 1 run in 8" is visible even without retries.

### How it works with xdist

xdist workers send every test report to the controller. The plugin registers its tracker **only on the controller** (it checks for `config.workerinput`), so each attempt is counted once. A pytester test runs a flaky test under `-n 2` to prove it.

### Why not an existing tool

Allure and the CI provider's test analytics can show retries. Building the plugin shows understanding of pytest's hook system (`pytest_runtest_logreport`, `pytest_sessionfinish`, `pytest_terminal_summary`, xdist's controller/worker split), and it adds two things those tools do not do by default: a budget that fails the build, and a quarantine verdict from history.

### What it does not do

It does not quarantine tests automatically. Skipping a test because it is flaky hides a possible real bug, so the decision stays with a person. The report gives them the evidence.

## 5. The flaky-test demo

`tests/demo/test_recommendations_race.py` has two tests that check the same thing: the product page shows its recommendation.

- `test_recommendations_naive_sleep` waits a fixed 300 ms and then counts the items once.
- `test_recommendations_auto_wait` uses `expect(...).to_have_count(1)`, which retries until true or until the 5 second timeout.

The CI job sets `CHAOS_MAX_DELAY_MS=600`, runs each test 20 times with 2 retries, and then runs `python -m flakehunter.report check`, which passes only if the naive test was caught and the fixed one stayed stable.

Results from three CI runs of the demo (20 runs of each test per CI run, up to 2 retries each):

| CI run | Naive sleep: failed attempts | Naive sleep: still red after 2 retries | Auto-wait: failed attempts |
|---|---|---|---|
| 1 | 9 of 27 | 2 of 20 | 0 of 20 |
| 2 | 12 of 30 | 2 of 20 | 0 of 20 |
| 3 | 23 of 38 | 5 of 20 | 0 of 20 |

Two things stand out. Retries did not save the naive test: it still broke the build in every CI run. And the same check written with an auto-retrying assertion never failed once in 60 runs.

The lesson: the fix for this kind of flakiness is to wait for a condition, not to add retries or a longer sleep. A longer sleep makes every run slower and still fails on a slow day.

## 6. Bugs the suite found while it was being built

- **Logout broke the next request.** `POST /api/auth/logout` returned status 204 with a JSON body (`null`). A 204 must have no body, so the extra bytes stayed on the keep-alive connection and the next request on it was reset. `test_logout_ends_the_session` failed with "Connection reset by peer", and the API call log attached to the failure showed the 204 right before it. Fixed by returning an empty `Response(status_code=204)`.
- **One of my own tests was flaky.** `test_login_does_not_redirect_to_other_sites` compared the whole address with the home page. The catalog page writes its filters into the address (`/?q=&category=&sort=name`) a moment after it loads, so the test passed or failed depending on which happened first. It passed in its first CI runs and failed in one timing run with 4 workers. The fix was the same lesson as the demo: compare what matters (host and path) and wait on a condition (`wait_for_path`) instead of a URL pattern that the page might already have moved past.
- **Weaker locking is caught.** As a mutation check, I changed checkout from `BEGIN IMMEDIATE` to a plain `BEGIN`. `test_parallel_checkouts_never_oversell` (10 shoppers, 3 units) failed on every try: only 2 orders succeeded and the rest got HTTP 500 ("database is locked") instead of a clean "sold out" 409. The CHECK constraint `stock >= 0` stopped an actual oversell, so the bug showed as server errors, which is still a bug.

## 7. Measured results

All numbers come from GitHub Actions runs on `ubuntu-latest` (a private repository runner with 2 CPU cores).

**Suite size:** 100 tests: 50 API, 33 UI (run in Chromium and Firefox), 17 for the plugin. The UI suite covers login, registration, open-redirect protection, search, filters, sorting, product pages, cart changes, promo codes, checkout, a stock race, double-click safety, order history, access to other users' orders, and basic accessibility.

**Stability:** in three CI runs of the final code, the UI suite ran 18 times (15 in Chromium, 3 in Firefox) and the API suite 3 times. Every test passed first time in every run: 0 flaky, 0 retries.

**Speed:**

| Run | Time |
|---|---|
| 67 API and plugin tests, parallel | 2.6 to 3.7 s |
| 33 UI tests, Chromium, serial | 7.5 to 9.2 s |
| 33 UI tests, Firefox, parallel with retries and failure tracing | 26.6 to 39.3 s |

**Parallel runs did not help on this machine**, and that is worth knowing. Three timing runs of the 33 UI tests in Chromium:

| Workers | Tracing | Time (3 runs) |
|---|---|---|
| 1 (serial) | off | 7.5, 9.2, 8.2 s |
| 2 | off | 7.6, 7.8, 9.0 s |
| 4 | off | 9.0, 9.7, 10.3 s |
| 2 | on, for every test | 12.5, 15.0, 12.8 s |

Each xdist worker starts its own Python process and browser, and the runner has 2 CPU cores, so with a 9 second suite the start-up cost eats the gain, and 4 workers are slower than 2. Parallel runs start to pay off when the suite takes minutes, or on a bigger runner. Recording a trace for every test costs about 50% more time, which is why traces are kept only for failures.

## 8. CI pipeline

| Job | What it runs | Artifacts |
|---|---|---|
| API and plugin tests | 50 API tests and 17 plugin tests in parallel, flaky budget 0 | JUnit XML, flake report |
| UI tests (Chromium, Firefox) | 33 browser tests in parallel, 2 retries, flaky budget 1, history kept between runs | JUnit XML, flake report, history page, Playwright traces and screenshots of failures |
| Flaky-test demo | the race demo, 20 runs each, then the check | demo report |

Traces are kept only for failed tests (`--tracing retain-on-failure`). Open one with `playwright show-trace trace.zip` to step through every action with DOM snapshots, network calls and console logs. That is usually enough to fix a CI-only failure without reproducing it locally.

## 9. Limits and what I would add next

- **Visual regression** with `expect(page).to_have_screenshot()`. Left out because screenshots differ between operating systems and fonts, and baseline management deserves its own design.
- **Full accessibility audits** with axe-core. The current checks (every field has a label, errors are announced) need no extra dependency.
- **WebKit.** It needs extra system packages on Linux runners; adding it is one matrix entry.
- **Sharding** across machines (`--shard` style splitting by file timing) once the suite outgrows one runner.
- **Sessions never expire** in ShopLite. A real app would have expiry and the suite would test it.
- **SQLite** is right for a test target but serialises writers. The concurrency tests prove correctness, not throughput.

## 10. Questions an interviewer might ask

**Why page objects, and what do you not put in them?** They keep locators and actions in one place so a markup change is a one-line fix. Assertions stay in tests so the test reads as a specification. I also avoid a deep inheritance tree; a small base class is enough.

**How do you stop parallel tests from interfering?** Each test makes its own data through the API with unique names, products made for tests are unlisted, and the database is reset once by the controller before workers start. No test depends on another test's leftovers or order.

**A test passes locally and fails in CI. What do you do?** Open the trace from the failed run first. It shows the DOM, network and console at each step. Then look at the flake report: if the test is flaky (fails and passes on the same commit), it is usually a timing assumption, such as a fixed sleep or reading the page before an async call finished.

**Are retries good or bad?** Both. They keep the pipeline usable, but they hide flakiness. I use retries together with a flaky budget and a history, so flaky tests are visible and get fixed.

**Why Playwright over Selenium?** Auto-waiting on actions and assertions removes most timing bugs, browser contexts make isolation cheap, traces make CI failures debuggable, and the API request context shares cookies with the browser. Selenium is still a fine choice where the grid, language or browser support requires it.

**How do you test an API contract?** Pydantic models with `extra="forbid"` validate every response. In a larger system I would add consumer-driven contract tests (for example Pact) so the provider's pipeline fails before it breaks a consumer.

**How did you prove the concurrency test is meaningful?** By breaking the code on purpose (plain `BEGIN` instead of `BEGIN IMMEDIATE`) and checking that the test failed. A test that cannot fail proves nothing.

**What would you measure about a test suite?** Run time and how it scales with workers, flaky rate per test over time, time to diagnose a failure, and which tests never fail (candidates to delete or move to a lower level).
