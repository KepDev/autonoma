"""End-to-end: real Chromium + AgentLoop against a local app (LLM stubbed).
Skipped automatically when Playwright's Chromium isn't installed."""
import asyncio
import functools
import http.server
import os
import tempfile
import threading

import pytest

pytest.importorskip("playwright")

from agent.loop import AgentLoop  # noqa: E402

PAGE = """<html><head><title>Demo</title></head><body>
<form onsubmit="event.preventDefault();document.getElementById('o').textContent='Welcome alice'">
<input id="user" name="user" placeholder="Username"><input id="pass" name="pass" type="password" placeholder="Password">
<button type="submit">Login</button></form><div id="o"></div>
<script>console.error("analytics failed");fetch("/api/broken")</script></body></html>"""


class _LLM:
    name = "stub"

    async def complete(self, system, user, json_mode=False):
        return '{"action":"finish","detail":""}'


@pytest.fixture
def app_url():
    d = tempfile.mkdtemp()
    with open(os.path.join(d, "index.html"), "w") as fh:
        fh.write(PAGE)

    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=d))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}/index.html"
    srv.shutdown()


def test_works_with_no_llm_at_all(app_url, tmp_path):
    """The headline open-source promise: no LLM, no cloud, still a real verdict."""
    goal = f"Go to {app_url} then type alice in Username and secret in Password, click Login and verify Welcome alice"
    try:
        result = asyncio.run(AgentLoop(None, timeout_s=90).run(goal, artifacts_dir=str(tmp_path)))
    except Exception as exc:  # noqa: BLE001
        if "Executable doesn't exist" in str(exc):
            pytest.skip("chromium not installed")
        raise
    assert result.passed, result.verdict
    assert any(f.type == "console_error" for f in result.findings)


def test_login_flow_reports_pass_and_passive_findings(app_url, tmp_path):
    goal = f"Go to {app_url} then type alice in Username and secret in Password, click Login and verify Welcome alice"
    try:
        result = asyncio.run(AgentLoop(_LLM(), timeout_s=90).run(goal, artifacts_dir=str(tmp_path)))
    except Exception as exc:  # noqa: BLE001
        if "Executable doesn't exist" in str(exc):
            pytest.skip("chromium not installed")
        raise
    assert result.passed, result.verdict
    types = {f.type for f in result.findings}
    assert "console_error" in types and "http_error" in types
    a11y = [f for f in result.findings if f.type == "accessibility"]
    assert any(f.message.startswith("html-has-lang") for f in a11y), [f.message for f in a11y]
    assert all(f.severity in ("medium", "low") for f in a11y)
    assert any(s.action == "assert" and s.status == "ok" for s in result.steps)
