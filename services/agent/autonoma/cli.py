"""Standalone Autonoma: run one goal or one test case directly, with NO server,
database, Redis or Docker. Works with or without an LLM.

  python -m autonoma.cli "Go to https://example.com and verify the page contains Example Domain"
  python -m autonoma.cli --case login.json --report report.html --fail-on medium

Exit codes: 0 passed (no finding at/above --fail-on) | 1 failed | 2 usage error | 130 cancelled
"""
from __future__ import annotations

import argparse
import asyncio
import html
import json
import os
import sys
import tempfile

from autonoma.generator import from_structured
from autonoma.loop import AgentLoop, RunResult
from autonoma.providers import get_provider

SEVERITY = {"low": 0, "warning": 1, "medium": 2, "high": 3}


def blocking(result: RunResult, fail_on: str) -> list:
    if fail_on == "none":
        return []
    return [f for f in result.findings if SEVERITY.get(f.severity, 0) >= SEVERITY[fail_on]]


def render_report(goal: str, result: RunResult) -> str:
    e = lambda v: html.escape(str(v if v is not None else ""), quote=True)  # noqa: E731
    rows = "".join(
        f"<tr><td>{s.idx + 1}</td><td>{e(s.action)}</td><td>{e(s.detail)}</td>"
        f"<td class=\"{e(s.status)}\">{e(s.status)}</td><td>{e(s.observation[:300])}</td></tr>"
        for s in result.steps)
    finds = "".join(
        f"<li><b class=\"sev-{e(f.severity)}\">[{e(f.severity)}]</b> {e(f.type)} "
        f"(step {f.step_idx + 1}): {e(f.message)}</li>" for f in result.findings)
    verdict = "PASSED" if result.passed else "FAILED"
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<title>Autonoma report</title><style>
body{{font:15px/1.5 system-ui,sans-serif;max-width:960px;margin:2rem auto;padding:0 1rem;color:#1b2430}}
table{{border-collapse:collapse;width:100%}}td,th{{border:1px solid #d5dbe3;padding:.4rem .6rem;text-align:left;vertical-align:top;overflow-wrap:anywhere}}
th{{background:#f1f4f8}}.ok{{color:#146c43}}.failed,.error{{color:#b02a37}}.sev-high{{color:#b02a37}}
</style></head><body><h1>Autonoma report — {verdict}</h1>
<p><b>Goal:</b> {e(goal)}<br><b>Verdict:</b> {e(result.verdict)}</p>
<h2>Steps</h2><table><thead><tr><th>#</th><th>Action</th><th>Detail</th><th>Status</th><th>Observation</th></tr></thead>
<tbody>{rows}</tbody></table>
<h2>Findings</h2>{'<ul>' + finds + '</ul>' if finds else '<p><em>None.</em></p>'}
</body></html>"""


def load_case(path: str) -> tuple[str, list[dict]]:
    with open(path, encoding="utf-8") as fh:
        tc = json.load(fh)
    steps, _base = from_structured(tc)
    return tc.get("name") or os.path.basename(path), steps


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="autonoma", description=__doc__.split("\n\n")[0])
    p.add_argument("goal", nargs="?", help="goal in natural language (needs a URL; add 'verify ...' for a check)")
    p.add_argument("--case", help="structured test case (JSON) instead of a goal")
    p.add_argument("--out", help="artifacts directory (video, screenshots); default: temp dir")
    p.add_argument("--report", help="write an HTML report here")
    p.add_argument("--fail-on", choices=[*SEVERITY, "none"], default="high")
    p.add_argument("--timeout", type=int, default=None, help="wall-clock cap in seconds")
    p.add_argument("--auto-approve", action="store_true", help="allow risky steps (payments, deletes)")
    p.add_argument("--headed", action="store_true", help="show the browser window")
    args = p.parse_args(argv)
    if bool(args.goal) == bool(args.case):
        p.error("give exactly one of: a goal, or --case FILE")

    preset = None
    goal = args.goal
    if args.case:
        try:
            goal, preset = load_case(args.case)
        except (OSError, ValueError) as exc:
            print(f"ERROR: cannot read case: {exc}", file=sys.stderr)
            return 2
    out = args.out or tempfile.mkdtemp(prefix="autonoma-")
    os.makedirs(out, exist_ok=True)

    provider = get_provider()
    print(f"[autonoma] LLM: {provider.name}  artifacts: {out}", file=sys.stderr)

    async def on_step(ev: dict) -> None:
        if "idx" in ev:
            print(f"  {ev['idx'] + 1:>2}. {ev['action']:<9} {ev['detail'][:70]}  -> {ev['status']}")

    loop = AgentLoop(provider, timeout_s=args.timeout)
    try:
        result = asyncio.run(loop.run(goal, artifacts_dir=out, on_step=on_step,
                                      approved=args.auto_approve, preset_steps=preset))
    except KeyboardInterrupt:
        return 130
    except Exception as exc:  # noqa: BLE001
        if "Executable doesn't exist" in str(exc):
            print("ERROR: Chromium is not installed for this Playwright version.\n"
                  "Run once:  playwright install chromium", file=sys.stderr)
        else:
            print(f"ERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2

    if args.report:
        with open(args.report, "w", encoding="utf-8") as fh:
            fh.write(render_report(goal, result))
    print(f"[{'PASSED' if result.passed else 'FAILED'}] {result.verdict}")
    for f in result.findings:
        print(f"  - [{f.severity}] {f.type}: {f.message}")
    if result.cancelled:
        return 130
    if not result.passed:
        return 1
    if blocking(result, args.fail_on):
        print(f"Failing: finding(s) at severity >= {args.fail_on}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
