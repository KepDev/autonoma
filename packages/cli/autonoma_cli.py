#!/usr/bin/env python3
"""Autonoma CI client (stdlib only). Runs a goal and fails the build if it fails.

  export AUTONOMA_URL=https://autonoma.example.com
  export AUTONOMA_TOKEN=<jwt>            # or AUTONOMA_EMAIL + AUTONOMA_PASSWORD
  python autonoma_cli.py run "Go to https://staging.app and verify login works" \
      --report report.html --fail-on high

Exit codes: 0 passed (and no finding at/above --fail-on) | 1 failed | 2 usage/error | 3 timeout
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request

SEVERITY = {"low": 0, "warning": 1, "medium": 2, "high": 3}
TERMINAL = {"passed", "failed", "error", "cancelled"}


def _request(base: str, path: str, token: str | None = None, body: dict | None = None,
             raw: bool = False):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(base.rstrip("/") + path, data=data,
                                 method="POST" if body is not None else "GET")
    if data:
        req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(req, timeout=60) as resp:
        payload = resp.read()
    return payload if raw else json.loads(payload)


def get_token(base: str) -> str:
    token = os.getenv("AUTONOMA_TOKEN")
    if token:
        return token
    email, password = os.getenv("AUTONOMA_EMAIL"), os.getenv("AUTONOMA_PASSWORD")
    if not (email and password):
        raise SystemExit("Set AUTONOMA_TOKEN or AUTONOMA_EMAIL + AUTONOMA_PASSWORD")
    return _request(base, "/auth/login", body={"email": email, "password": password})["access_token"]


def blocking_findings(detail: dict, fail_on: str) -> list[dict]:
    if fail_on == "none":
        return []
    floor = SEVERITY[fail_on]
    return [f for f in detail.get("findings", []) if SEVERITY.get(f["severity"], 0) >= floor]


def run_goal(base: str, token: str, prompt: str, timeout: int, poll: float = 3.0,
             auto_approve: bool = False) -> dict:
    run = _request(base, "/runs", token, {"prompt": prompt, "auto_approve": auto_approve})
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        detail = _request(base, f"/runs/{run['id']}", token)
        if detail["status"] in TERMINAL:
            return detail
        time.sleep(poll)
    try:
        _request(base, f"/runs/{run['id']}/cancel", token, {})
    except urllib.error.URLError:
        pass
    raise TimeoutError(f"run {run['id']} did not finish within {timeout}s")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="autonoma")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="run a goal and wait for the verdict")
    r.add_argument("prompt")
    r.add_argument("--url", default=os.getenv("AUTONOMA_URL", "http://localhost:8000"))
    r.add_argument("--timeout", type=int, default=900)
    r.add_argument("--report", help="write the HTML report to this path")
    r.add_argument("--fail-on", choices=[*SEVERITY, "none"], default="high",
                   help="also fail when a finding of this severity or above exists")
    r.add_argument("--auto-approve", action="store_true", help="allow risky steps (payments, deletes)")
    args = p.parse_args(argv)

    try:
        token = get_token(args.url)
        detail = run_goal(args.url, token, args.prompt, args.timeout, auto_approve=args.auto_approve)
    except TimeoutError as exc:
        print(f"TIMEOUT: {exc}", file=sys.stderr)
        return 3
    except (urllib.error.URLError, SystemExit, KeyError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    if args.report:
        html = _request(args.url, f"/runs/{detail['id']}/report?format=html", token, raw=True)
        with open(args.report, "wb") as fh:
            fh.write(html)
    blockers = blocking_findings(detail, args.fail_on)
    print(f"[{detail['status'].upper()}] {detail.get('verdict') or ''}")
    for f in detail.get("findings", []):
        print(f"  - [{f['severity']}] {f['type']}: {f['message']}")
    if detail["status"] != "passed":
        return 1
    if blockers:
        print(f"Failing build: {len(blockers)} finding(s) at severity >= {args.fail_on}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
