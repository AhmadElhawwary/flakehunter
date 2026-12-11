"""FlakeHunter pytest plugin.

Retries (pytest-rerunfailures) keep a pipeline green when a test fails once and
then passes. That is useful, but it hides the problem. This plugin watches every
attempt, marks a test flaky when the same code both failed and passed, writes a
report (JSON, Markdown, HTML), can fail the run when there are more flaky tests
than a budget allows, and appends each run to a history file so flakiness can be
tracked across CI runs.

Works with pytest-xdist: workers send their reports to the controller, and only
the controller records them.
"""
import json
import os
import re
import time
from collections import OrderedDict
from datetime import datetime, timezone

import pytest

from . import report as render

_ID = re.compile(r"^(?P<head>.*)\[(?P<params>.*)\]$")
_REPEAT = re.compile(r"(?:^|-)\d+-\d+$")


def group_id(nodeid: str) -> str:
    """Drop pytest-repeat's "-3-25" suffix so repeated runs of one test group together."""
    m = _ID.match(nodeid)
    if not m:
        return nodeid
    params = _REPEAT.sub("", m.group("params"))
    return f"{m.group('head')}[{params}]" if params else m.group("head")


def short_error(report) -> str:
    crash = getattr(report.longrepr, "reprcrash", None)
    text = crash.message if crash is not None else str(report.longrepr or "")
    line = text.strip().splitlines()[0] if text.strip() else "failed"
    return line[:240]


def pytest_addoption(parser):
    group = parser.getgroup("flakehunter", "flaky test detection")
    group.addoption("--flake-report", default="reports", metavar="DIR",
                    help="folder for flake-report.json/.md/.html (default: reports). Use 'none' to turn off.")
    group.addoption("--flake-budget", type=int, default=None, metavar="N",
                    help="fail the run when more than N tests are flaky, even if retries made them pass")
    group.addoption("--flake-history", default=None, metavar="FILE",
                    help="append this run's results to a JSON lines history file")
    group.addoption("--flake-label", default="", help="label stored with the run (for example the browser)")


def pytest_configure(config):
    if hasattr(config, "workerinput"):  # an xdist worker: the controller does the counting
        return
    config.pluginmanager.register(FlakeTracker(config), "flakehunter-tracker")


class Execution:
    """One run of one test item, which can take several attempts when retried."""

    __slots__ = ("failed_attempts", "final", "errors", "duration")

    def __init__(self):
        self.failed_attempts = 0
        self.final = None
        self.errors: list[str] = []
        self.duration = 0.0

    @property
    def attempts(self) -> int:
        return self.failed_attempts + (1 if self.final in ("passed", "failed", "error") else 0)


class FlakeTracker:
    def __init__(self, config):
        self.config = config
        self.executions: "OrderedDict[str, Execution]" = OrderedDict()
        self.started = time.time()

    # -------------------------------------------------------------- collecting

    def pytest_runtest_logreport(self, report):
        ex = self.executions.setdefault(report.nodeid, Execution())
        ex.duration += report.duration
        if report.outcome == "rerun":  # a failed attempt that pytest-rerunfailures will retry
            ex.failed_attempts += 1
            ex.errors.append(short_error(report))
            return
        if report.when == "setup":
            if report.failed:
                ex.final = "error"
                ex.errors.append(short_error(report))
            elif report.skipped:
                ex.final = "skipped"
        elif report.when == "call":
            if hasattr(report, "wasxfail"):
                ex.final = "skipped"  # xfail and xpass are expected states, not flakiness
            elif report.failed:
                ex.final = "failed"
                ex.errors.append(short_error(report))
            else:
                ex.final = report.outcome  # passed or skipped
        elif report.when == "teardown" and report.failed:
            ex.final = "error"
            ex.errors.append(short_error(report))

    # -------------------------------------------------------------- summarising

    def summary(self) -> dict:
        groups: "OrderedDict[str, list[Execution]]" = OrderedDict()
        for nodeid, ex in self.executions.items():
            if ex.final is None:
                continue
            groups.setdefault(group_id(nodeid), []).append(ex)

        tests = []
        for gid, runs in groups.items():
            ran = [r for r in runs if r.final != "skipped"]
            attempts = sum(r.attempts for r in ran)
            failed_attempts = sum(r.failed_attempts + (1 if r.final in ("failed", "error") else 0) for r in ran)
            passed_first = sum(1 for r in ran if r.final == "passed" and r.failed_attempts == 0)
            passed_retry = sum(1 for r in ran if r.final == "passed" and r.failed_attempts > 0)
            failed = sum(1 for r in ran if r.final in ("failed", "error"))
            if not ran:
                status = "skipped"
            elif failed_attempts == 0:
                status = "stable"
            elif failed_attempts == attempts:
                status = "failing"
            else:
                status = "flaky"  # the same code both failed and passed
            errors = list(OrderedDict.fromkeys(e for r in ran for e in r.errors))[:3]
            tests.append({
                "id": gid, "status": status, "executions": len(ran), "attempts": attempts,
                "failed_attempts": failed_attempts, "passed_first_try": passed_first,
                "passed_after_retry": passed_retry, "failed": failed,
                "flake_rate": round(failed_attempts / attempts, 4) if attempts else 0.0,
                "duration_s": round(sum(r.duration for r in runs), 3), "errors": errors,
            })

        order = {"failing": 0, "flaky": 1, "stable": 2, "skipped": 3}
        tests.sort(key=lambda t: (order[t["status"]], -t["flake_rate"], t["id"]))
        count = lambda s: sum(1 for t in tests if t["status"] == s)  # noqa: E731
        budget = self.config.getoption("flake_budget")
        return {
            "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "label": self.config.getoption("flake_label"),
            "commit": os.environ.get("GITHUB_SHA", ""),
            "duration_s": round(time.time() - self.started, 2),
            "totals": {
                "tests": len(tests), "stable": count("stable"), "flaky": count("flaky"),
                "failing": count("failing"), "skipped": count("skipped"),
                "executions": sum(t["executions"] for t in tests),
                "attempts": sum(t["attempts"] for t in tests),
                "retries": sum(t["attempts"] - t["executions"] for t in tests),
            },
            "budget": budget,
            "budget_exceeded": budget is not None and count("flaky") > budget,
            "tests": tests,
        }

    # -------------------------------------------------------------- output

    @pytest.hookimpl(trylast=True)
    def pytest_sessionfinish(self, session, exitstatus):
        data = self.summary()
        self.data = data
        out = self.config.getoption("flake_report")
        if out and out.lower() != "none":
            os.makedirs(out, exist_ok=True)
            with open(os.path.join(out, "flake-report.json"), "w", encoding="utf-8") as fh:
                json.dump(data, fh, indent=2)
            with open(os.path.join(out, "flake-report.md"), "w", encoding="utf-8") as fh:
                fh.write(render.render_markdown(data))
            with open(os.path.join(out, "flake-report.html"), "w", encoding="utf-8") as fh:
                fh.write(render.render_html(data))
        summary_file = os.environ.get("GITHUB_STEP_SUMMARY")
        if summary_file:
            with open(summary_file, "a", encoding="utf-8") as fh:
                fh.write(render.render_markdown(data) + "\n")
        history = self.config.getoption("flake_history")
        if history:
            render.append_history(history, data)
        if data["budget_exceeded"] and session.exitstatus == pytest.ExitCode.OK:
            session.exitstatus = pytest.ExitCode.TESTS_FAILED

    def pytest_terminal_summary(self, terminalreporter):
        data = getattr(self, "data", None) or self.summary()
        t = data["totals"]
        if not t["tests"]:
            return  # nothing ran (for example --collect-only)
        tr = terminalreporter
        tr.section("FlakeHunter")
        tr.write_line(f"{t['tests']} tests, {t['stable']} stable, {t['flaky']} flaky, "
                      f"{t['failing']} failing, {t['retries']} retries")
        for test in data["tests"]:
            if test["status"] == "flaky":
                tr.write_line(f"FLAKY  {test['id']}  failed {test['failed_attempts']} of "
                              f"{test['attempts']} attempts: {test['errors'][0] if test['errors'] else ''}",
                              yellow=True)
        if data["budget_exceeded"]:
            tr.write_line(f"Flaky budget exceeded: {t['flaky']} flaky tests, budget is {data['budget']}.",
                          red=True, bold=True)
