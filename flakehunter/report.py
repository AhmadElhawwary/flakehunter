"""Report rendering and the command line tool.

    python -m flakehunter.report history reports/history.jsonl --html reports/history.html
    python -m flakehunter.report check reports/flake-report.json --expect-flaky NAME --expect-stable NAME
"""
import argparse
import html
import json
import os
import sys
from collections import OrderedDict

STATUS_ICON = {"failing": "❌", "flaky": "⚠️", "stable": "✅", "skipped": "⏭️", "quarantine": "🧪"}


def _pct(x: float) -> str:
    return f"{x * 100:.1f}%"


# ------------------------------------------------------------------ one run

def render_markdown(data: dict) -> str:
    t = data["totals"]
    label = f" ({data['label']})" if data.get("label") else ""
    lines = [
        f"## FlakeHunter report{label}",
        "",
        f"**{t['tests']} tests**: {t['stable']} stable, {t['flaky']} flaky, {t['failing']} failing, "
        f"{t['skipped']} skipped. {t['retries']} retries over {t['attempts']} attempts in {data['duration_s']} s.",
    ]
    if data.get("budget") is not None:
        verdict = "exceeded" if data["budget_exceeded"] else "within budget"
        lines.append(f"Flaky budget: {data['budget']} ({verdict}).")
    unstable = [x for x in data["tests"] if x["status"] in ("flaky", "failing")]
    if unstable:
        lines += ["", "| Status | Test | Failed attempts | Flake rate | First error |", "|---|---|---|---|---|"]
        for x in unstable:
            err = (x["errors"][0] if x["errors"] else "").replace("|", "\\|")
            lines.append(f"| {STATUS_ICON[x['status']]} {x['status']} | `{x['id']}` | "
                         f"{x['failed_attempts']} of {x['attempts']} | {_pct(x['flake_rate'])} | {err} |")
    else:
        lines += ["", "No flaky or failing tests in this run."]
    return "\n".join(lines) + "\n"


_CSS = """
body{font:14px/1.45 system-ui,-apple-system,"Segoe UI",sans-serif;margin:24px;color:#17202a}
h1{font-size:20px;margin:0 0 4px} .muted{color:#5b6673}
.cards{display:flex;gap:12px;margin:16px 0;flex-wrap:wrap}
.card{border:1px solid #e4e7ec;border-radius:8px;padding:10px 14px;min-width:110px}
.card b{display:block;font-size:22px}
table{border-collapse:collapse;width:100%} th,td{padding:6px 8px;border-bottom:1px solid #e4e7ec;text-align:left;vertical-align:top}
th{background:#f6f7f9} code{font-size:12px}
.s{padding:2px 8px;border-radius:999px;font-size:12px;font-weight:600}
.s-failing{background:#fee4e2;color:#912018}.s-flaky{background:#fef0c7;color:#93370d}
.s-stable{background:#dcfae6;color:#085d3a}.s-skipped{background:#eaecf0;color:#344054}
.s-quarantine{background:#ebe9fe;color:#3e1c96}
.bar{display:inline-block;width:120px;height:8px;background:#dcfae6;border-radius:4px;overflow:hidden;vertical-align:middle}
.bar i{display:block;height:100%;background:#f97066}
.err{color:#912018;font-family:ui-monospace,monospace;font-size:12px}
"""


def _page(title: str, subtitle: str, cards: list[tuple[str, object]], head: list[str], rows: list[list[str]]) -> str:
    esc = html.escape
    out = [f"<!doctype html><html lang='en'><head><meta charset='utf-8'><title>{esc(title)}</title>",
           f"<style>{_CSS}</style></head><body><h1>{esc(title)}</h1><p class='muted'>{esc(subtitle)}</p>",
           "<div class='cards'>"]
    out += [f"<div class='card'><b>{esc(str(v))}</b>{esc(k)}</div>" for k, v in cards]
    out.append("</div><table><thead><tr>" + "".join(f"<th>{esc(h)}</th>" for h in head) + "</tr></thead><tbody>")
    out += ["<tr>" + "".join(f"<td>{c}</td>" for c in row) + "</tr>" for row in rows]  # cells are escaped by callers
    out.append("</tbody></table></body></html>\n")
    return "".join(out)


def _badge(status: str) -> str:
    return f"<span class='s s-{html.escape(status)}'>{html.escape(status)}</span>"


def _bar(rate: float) -> str:
    return f"<span class='bar' title='{_pct(rate)}'><i style='width:{rate * 100:.1f}%'></i></span> {_pct(rate)}"


def render_html(data: dict) -> str:
    t = data["totals"]
    rows = [[_badge(x["status"]), f"<code>{html.escape(x['id'])}</code>", str(x["executions"]),
             f"{x['failed_attempts']} of {x['attempts']}", _bar(x["flake_rate"]), f"{x['duration_s']:.2f} s",
             "<br>".join(f"<span class='err'>{html.escape(e)}</span>" for e in x["errors"])]
            for x in data["tests"]]
    subtitle = f"{data['generated_at']}  {data.get('label') or ''}  {data.get('commit', '')[:8]}"
    cards = [("tests", t["tests"]), ("stable", t["stable"]), ("flaky", t["flaky"]), ("failing", t["failing"]),
             ("retries", t["retries"]), ("seconds", data["duration_s"])]
    return _page("FlakeHunter report", subtitle, cards,
                 ["Status", "Test", "Runs", "Failed attempts", "Flake rate", "Time", "Errors"], rows)


# ------------------------------------------------------------------ history across runs

def append_history(path: str, data: dict) -> None:
    record = {
        "time": data["generated_at"], "label": data.get("label", ""), "commit": data.get("commit", ""),
        "tests": {x["id"]: {"status": x["status"], "attempts": x["attempts"], "failed_attempts": x["failed_attempts"]}
                  for x in data["tests"] if x["status"] != "skipped"},
    }
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(record) + "\n")


def load_history(path: str) -> list[dict]:
    runs = []
    if not os.path.exists(path):
        return runs  # first run, or the cache was empty
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                try:
                    runs.append(json.loads(line))
                except json.JSONDecodeError:
                    continue  # one damaged line should not lose the whole history
    return runs


def summarise_history(runs: list[dict], min_runs: int = 5, quarantine_rate: float = 0.05) -> dict:
    stats: "OrderedDict[str, dict]" = OrderedDict()
    for run in runs:
        for tid, r in run.get("tests", {}).items():
            s = stats.setdefault(tid, {"id": tid, "runs": 0, "flaky_runs": 0, "failing_runs": 0,
                                       "attempts": 0, "failed_attempts": 0, "last_bad": None})
            s["runs"] += 1
            s["attempts"] += r["attempts"]
            s["failed_attempts"] += r["failed_attempts"]
            if r["status"] == "flaky":
                s["flaky_runs"] += 1
                s["last_bad"] = run.get("time")
            elif r["status"] == "failing":
                s["failing_runs"] += 1
                s["last_bad"] = run.get("time")
    tests = []
    for s in stats.values():
        s["flaky_run_rate"] = round(s["flaky_runs"] / s["runs"], 4)
        s["attempt_fail_rate"] = round(s["failed_attempts"] / s["attempts"], 4) if s["attempts"] else 0.0
        if s["runs"] >= min_runs and s["flaky_run_rate"] >= quarantine_rate:
            s["verdict"] = "quarantine"   # flaky often enough to fix or isolate
        elif s["flaky_runs"]:
            s["verdict"] = "flaky"
        elif s["failing_runs"]:
            s["verdict"] = "failing"
        else:
            s["verdict"] = "stable"
        tests.append(s)
    order = {"quarantine": 0, "flaky": 1, "failing": 2, "stable": 3}
    tests.sort(key=lambda s: (order[s["verdict"]], -s["flaky_run_rate"], s["id"]))
    return {"runs": len(runs), "min_runs": min_runs, "quarantine_rate": quarantine_rate, "tests": tests}


def render_history_html(summary: dict) -> str:
    rows = [[_badge(s["verdict"]), f"<code>{html.escape(s['id'])}</code>", str(s["runs"]),
             f"{s['flaky_runs']}", f"{s['failing_runs']}", _bar(s["flaky_run_rate"]),
             html.escape(s["last_bad"] or "")] for s in summary["tests"]]
    count = lambda v: sum(1 for s in summary["tests"] if s["verdict"] == v)  # noqa: E731
    cards = [("runs", summary["runs"]), ("tests", len(summary["tests"])), ("quarantine", count("quarantine")),
             ("flaky", count("flaky")), ("stable", count("stable"))]
    sub = (f"Quarantine = flaky in at least {_pct(summary['quarantine_rate'])} of runs, "
           f"after at least {summary['min_runs']} runs.")
    return _page("FlakeHunter history", sub, cards,
                 ["Verdict", "Test", "Runs", "Flaky runs", "Failing runs", "Flaky run rate", "Last bad run"], rows)


def render_history_markdown(summary: dict) -> str:
    bad = [s for s in summary["tests"] if s["verdict"] != "stable"]
    lines = [f"## FlakeHunter history: {summary['runs']} runs, {len(summary['tests'])} tests", ""]
    if not bad:
        return "\n".join(lines + ["Every test passed first time in every run."]) + "\n"
    lines += ["| Verdict | Test | Flaky runs | Flaky run rate |", "|---|---|---|---|"]
    lines += [f"| {STATUS_ICON[s['verdict']]} {s['verdict']} | `{s['id']}` | {s['flaky_runs']} of {s['runs']} | "
              f"{_pct(s['flaky_run_rate'])} |" for s in bad]
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------------ command line

def _find(data: dict, name: str) -> list[dict]:
    return [t for t in data["tests"] if name in t["id"]]


def check(data: dict, expect_flaky: list[str], expect_stable: list[str]) -> list[str]:
    """Used by the flaky-test demo to prove the detector catches a flaky test and
    does not blame a stable one. Returns a list of problems (empty means pass)."""
    problems = []
    for name in expect_flaky:
        found = _find(data, name)
        if not found:
            problems.append(f"{name}: not found in the report")
        elif not any(t["status"] in ("flaky", "failing") and t["failed_attempts"] for t in found):
            problems.append(f"{name}: expected to be caught as flaky, but every attempt passed")
    for name in expect_stable:
        found = _find(data, name)
        if not found:
            problems.append(f"{name}: not found in the report")
        for t in found:
            if t["status"] != "stable":
                problems.append(f"{name}: expected stable, got {t['status']} ({t['failed_attempts']} failed attempts)")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m flakehunter.report")
    sub = parser.add_subparsers(dest="cmd", required=True)
    h = sub.add_parser("history", help="summarise a history file across runs")
    h.add_argument("file")
    h.add_argument("--html")
    h.add_argument("--md")
    h.add_argument("--min-runs", type=int, default=5)
    h.add_argument("--quarantine-rate", type=float, default=0.05)
    c = sub.add_parser("check", help="check a run report against expectations")
    c.add_argument("file")
    c.add_argument("--expect-flaky", action="append", default=[])
    c.add_argument("--expect-stable", action="append", default=[])
    args = parser.parse_args(argv)

    if args.cmd == "history":
        summary = summarise_history(load_history(args.file), args.min_runs, args.quarantine_rate)
        md = render_history_markdown(summary)
        if args.html:
            with open(args.html, "w", encoding="utf-8") as fh:
                fh.write(render_history_html(summary))
        if args.md:
            with open(args.md, "w", encoding="utf-8") as fh:
                fh.write(md)
        print(md)
        return 0

    with open(args.file, encoding="utf-8") as fh:
        data = json.load(fh)
    for t in data["tests"]:
        if any(n in t["id"] for n in args.expect_flaky + args.expect_stable):
            print(f"{t['status']:8} {t['id']}  failed {t['failed_attempts']} of {t['attempts']} attempts "
                  f"over {t['executions']} runs")
    problems = check(data, args.expect_flaky, args.expect_stable)
    for p in problems:
        print("PROBLEM:", p)
    print("check passed" if not problems else "check failed")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
