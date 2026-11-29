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

from autonoma.loop import AgentLoop  # noqa: E402

PAGE = """<html><head><title>Demo</title></head><body>
<form onsubmit="event.preventDefault();document.getElementById('o').textContent=document.getElementById('pass').value==='secret'?'Welcome alice':'Invalid credentials'">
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


def test_standalone_cli_goal_and_report(app_url, tmp_path, monkeypatch):
    from autonoma import cli
    from autonoma.config import config
    monkeypatch.setattr(config, "llm_provider", "none")
    report = tmp_path / "r.html"
    goal = f"Go to {app_url} then type alice in Username and secret in Password, click Login and verify Welcome alice"
    rc = cli.main([goal, "--out", str(tmp_path / "art"), "--report", str(report), "--fail-on", "high"])
    assert rc == 0
    assert "PASSED" in report.read_text(encoding="utf-8") and "Welcome alice" in report.read_text(encoding="utf-8")
    # accessibility is medium/low, so --fail-on medium must now fail the build
    rc2 = cli.main([goal, "--out", str(tmp_path / "art2"), "--fail-on", "medium"])
    assert rc2 == 1


def test_standalone_cli_structured_case(app_url, tmp_path, monkeypatch):
    from autonoma import cli
    from autonoma.config import config
    monkeypatch.setattr(config, "llm_provider", "none")
    case = tmp_path / "login.json"
    case.write_text('{"name":"login","url":"%s","steps":['
                    '{"action":"type","target":"#user","value":"alice"},'
                    '{"action":"type","target":"#pass","value":"secret"},'
                    '{"action":"click","target":"Login"},'
                    '{"action":"assert","value":"Welcome alice"}]}' % app_url)
    assert cli.main(["--case", str(case), "--out", str(tmp_path / "a"), "--fail-on", "high"]) == 0


def test_standalone_cli_usage_errors():
    from autonoma import cli
    with pytest.raises(SystemExit):
        cli.main([])
    assert cli.main(["--case", "/nonexistent.json"]) == 2


def test_standalone_cli_explains_missing_browser(monkeypatch, capsys):
    from autonoma import cli
    from autonoma.config import config
    monkeypatch.setattr(config, "llm_provider", "none")

    async def boom(self, *a, **k):
        raise RuntimeError("BrowserType.launch: Executable doesn't exist at /x")
    monkeypatch.setattr(cli.AgentLoop, "run", boom)
    assert cli.main(["go to http://x.test and verify y"]) == 2
    assert "playwright install chromium" in capsys.readouterr().err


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
