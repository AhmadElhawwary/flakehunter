"""Tests for the FlakeHunter plugin itself, using pytest's own pytester fixture:
each test writes a tiny test file, runs pytest on it, and checks the report."""
import json

import pytest

from flakehunter import report
from flakehunter.plugin import group_id

pytest_plugins = ("pytester",)

FLAKY_ONCE = """
import pathlib
def test_flaky(tmp_path_factory):
    marker = pathlib.Path(__file__).with_suffix(".ran")
    if not marker.exists():
        marker.write_text("x")
        assert False, "first attempt fails"
"""


@pytest.fixture(autouse=True)
def _quiet_ci_summary(monkeypatch):
    # Inner runs must not write their reports into the real CI job summary.
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)


def run(pytester, *args):
    result = pytester.runpytest(
        "-p", "flakehunter.plugin", "-p", "no:playwright", "-p", "no:cacheprovider", "--flake-report", "out", *args)
    data = json.loads((pytester.path / "out" / "flake-report.json").read_text())
    return result, data


def by_id(data, name):
    return next(t for t in data["tests"] if t["id"].endswith(name))


def test_stable_test(pytester):
    pytester.makepyfile("def test_ok():\n    assert True\n")
    result, data = run(pytester)
    assert result.ret == 0
    assert by_id(data, "test_ok")["status"] == "stable"
    assert data["totals"] == {"tests": 1, "stable": 1, "flaky": 0, "failing": 0, "skipped": 0,
                              "executions": 1, "attempts": 1, "retries": 0}


def test_test_that_passes_on_retry_is_flaky(pytester):
    pytester.makepyfile(FLAKY_ONCE)
    result, data = run(pytester, "--reruns", "2")
    assert result.ret == 0  # the retry hid it from the exit code...
    t = by_id(data, "test_flaky")  # ...but not from the report
    assert t["status"] == "flaky"
    assert (t["attempts"], t["failed_attempts"], t["passed_after_retry"]) == (2, 1, 1)
    assert t["errors"] == ["AssertionError: first attempt fails\nassert False"[:240].splitlines()[0]]
    result.stdout.fnmatch_lines(["*FLAKY*test_flaky*failed 1 of 2 attempts*"])


def test_always_failing_test_is_failing_not_flaky(pytester):
    pytester.makepyfile("def test_bad():\n    assert 1 == 2\n")
    result, data = run(pytester, "--reruns", "2")
    assert result.ret == 1
    t = by_id(data, "test_bad")
    assert (t["status"], t["attempts"], t["failed_attempts"]) == ("failing", 3, 3)


def test_flake_budget_fails_a_green_run(pytester):
    pytester.makepyfile(FLAKY_ONCE)
    result, data = run(pytester, "--reruns", "1", "--flake-budget", "0")
    assert data["budget_exceeded"] is True
    assert result.ret == 1
    result.stdout.fnmatch_lines(["*Flaky budget exceeded: 1 flaky tests, budget is 0.*"])


def test_flake_budget_allows_up_to_n(pytester):
    pytester.makepyfile(FLAKY_ONCE)
    result, data = run(pytester, "--reruns", "1", "--flake-budget", "1")
    assert result.ret == 0 and data["budget_exceeded"] is False


def test_repeated_runs_are_grouped_and_mixed_results_mean_flaky(pytester):
    pytester.makepyfile("""
        import pytest
        @pytest.mark.parametrize("n", [1, 2, 3, 4])
        def test_alternating(n):
            assert n % 2 == 0
    """)
    # Parametrized cases are different tests, so two fail and two pass but none is flaky.
    _, data = run(pytester)
    assert {t["status"] for t in data["tests"]} == {"stable", "failing"}

    pytester.makepyfile(test_repeat="""
        import itertools
        counter = itertools.count()
        def test_every_other():
            assert next(counter) % 2 == 0
    """)
    _, data = run(pytester, "test_repeat.py", "--count", "4")
    t = by_id(data, "test_every_other")
    assert t["executions"] == 4 and t["failed"] == 2 and t["status"] == "flaky"


def test_works_with_xdist_workers(pytester):
    pytester.makepyfile(FLAKY_ONCE + "\ndef test_ok():\n    pass\n")
    result, data = run(pytester, "-n", "2", "--reruns", "2")
    assert result.ret == 0
    assert by_id(data, "test_flaky")["status"] == "flaky"
    assert by_id(data, "test_ok")["status"] == "stable"
    assert data["totals"]["tests"] == 2  # counted once, by the controller


def test_setup_errors_and_skips(pytester):
    pytester.makepyfile("""
        import pytest
        @pytest.fixture
        def broken():
            raise RuntimeError("database is down")
        def test_needs_fixture(broken):
            pass
        @pytest.mark.skip(reason="not today")
        def test_skipped():
            pass
        @pytest.mark.xfail(reason="known bug")
        def test_known_bug():
            assert False
    """)
    _, data = run(pytester)
    assert by_id(data, "test_needs_fixture")["status"] == "failing"
    assert "database is down" in by_id(data, "test_needs_fixture")["errors"][0]
    assert by_id(data, "test_skipped")["status"] == "skipped"
    assert by_id(data, "test_known_bug")["status"] == "skipped"


def test_html_report_escapes_test_ids(pytester):
    pytester.makepyfile("""
        import pytest
        @pytest.mark.parametrize("x", ["<script>alert(1)</script>"])
        def test_param(x):
            assert False, x
    """)
    run(pytester)
    page = (pytester.path / "out" / "flake-report.html").read_text()
    assert "<script>alert(1)</script>" not in page
    assert "&lt;script&gt;" in page


def test_history_across_runs_and_quarantine(pytester):
    pytester.makepyfile(FLAKY_ONCE + "\ndef test_ok():\n    pass\n")
    history = pytester.path / "history.jsonl"
    for _ in range(5):
        for f in pytester.path.glob("*.ran"):
            f.unlink()
        run(pytester, "--reruns", "1", "--flake-history", str(history))
    runs = report.load_history(str(history))
    assert len(runs) == 5
    summary = report.summarise_history(runs, min_runs=5, quarantine_rate=0.2)
    verdicts = {s["id"].split("::")[-1]: s["verdict"] for s in summary["tests"]}
    assert verdicts == {"test_flaky": "quarantine", "test_ok": "stable"}


def test_damaged_history_line_is_skipped(tmp_path):
    f = tmp_path / "h.jsonl"
    f.write_text('{"time": "t", "tests": {}}\nnot json\n{"time": "t2", "tests": {}}\n')
    assert len(report.load_history(str(f))) == 2


def test_check_command(tmp_path):
    data = {"tests": [
        {"id": "t.py::test_naive", "status": "flaky", "failed_attempts": 3, "attempts": 9, "executions": 5},
        {"id": "t.py::test_waits", "status": "stable", "failed_attempts": 0, "attempts": 5, "executions": 5},
    ]}
    f = tmp_path / "r.json"
    f.write_text(json.dumps(data))
    assert report.main(["check", str(f), "--expect-flaky", "test_naive", "--expect-stable", "test_waits"]) == 0
    assert report.main(["check", str(f), "--expect-flaky", "test_waits"]) == 1
    assert report.main(["check", str(f), "--expect-stable", "test_missing"]) == 1


@pytest.mark.parametrize("nodeid, expected", [
    ("t.py::test_a", "t.py::test_a"),
    ("t.py::test_a[1-25]", "t.py::test_a"),
    ("t.py::test_a[chromium-3-25]", "t.py::test_a[chromium]"),
    ("t.py::test_a[chromium]", "t.py::test_a[chromium]"),
    ("t.py::test_a[x-1]", "t.py::test_a[x-1]"),
])
def test_group_id(nodeid, expected):
    assert group_id(nodeid) == expected
