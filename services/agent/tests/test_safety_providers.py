import asyncio

import httpx
import pytest

from autonoma.config import config
from autonoma.loop import AgentLoop, StepResult
from autonoma.providers import get_provider
from autonoma.providers.http import post_json
from autonoma.safety import BlockedURL, check_url


def test_blocks_non_http_and_metadata():
    for bad in ("file:///etc/passwd", "javascript:alert(1)", "http://169.254.169.254/latest/meta-data"):
        with pytest.raises(BlockedURL):
            check_url(bad)
    check_url("http://127.0.0.1:3000")  # private allowed by default


def test_private_network_toggle_and_allowlist(monkeypatch):
    monkeypatch.setattr(config, "allow_private_network", False)
    with pytest.raises(BlockedURL):
        check_url("http://127.0.0.1/")
    with pytest.raises(BlockedURL):
        check_url("http://10.0.0.5/")
    monkeypatch.setattr(config, "allow_private_network", True)
    monkeypatch.setattr(config, "allowed_domains", ["example.com"])
    check_url("https://app.example.com/x")
    with pytest.raises(BlockedURL):
        check_url("https://evil.test/")


async def _retry_ok(monkeypatch):
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        return httpx.Response(503) if calls["n"] < 3 else httpx.Response(200, json={"ok": 1})

    monkeypatch.setattr(config, "llm_retries", 3)
    out = await post_json("http://x/y", {}, transport=httpx.MockTransport(handler), base_delay=0)
    assert out == {"ok": 1} and calls["n"] == 3


async def _fail_fast():
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        return httpx.Response(401)

    with pytest.raises(httpx.HTTPStatusError):
        await post_json("http://x/y", {}, transport=httpx.MockTransport(handler), base_delay=0)
    assert calls["n"] == 1


def test_post_json_retries_then_succeeds(monkeypatch):
    asyncio.run(_retry_ok(monkeypatch))


def test_post_json_fails_fast_on_4xx():
    asyncio.run(_fail_fast())


def test_provider_factory(monkeypatch):
    for name in ("openai", "gemini", "claude", "ollama", "none"):
        monkeypatch.setattr(config, "llm_provider", name)
        assert get_provider().name == name


def test_auto_falls_back_to_none_when_ollama_down(monkeypatch):
    monkeypatch.setattr(config, "llm_provider", "auto")
    monkeypatch.setattr(config, "ollama_base_url", "http://127.0.0.1:1")
    assert get_provider().name == "none"


def test_unreachable_llm_trips_breaker_once():
    class Down:
        name = "ollama"
        calls = 0

        async def complete(self, system, user, json_mode=False):
            Down.calls += 1
            raise httpx.ConnectError("refused")

    loop = AgentLoop(Down())
    d1 = asyncio.run(loop.decide_next("g", "obs", []))
    d2 = asyncio.run(loop.decide_next("g", "obs", []))
    assert d1["action"] == d2["action"] == "finish"
    assert Down.calls == 1 and loop.provider.unavailable


def test_llm_validator_gives_verdict_when_goal_has_no_assertion():
    seen = {}

    class P:
        name = "p"

        async def complete(self, system, user, json_mode=False):
            seen["user"] = user
            return '{"passed": true, "verdict": "looks good"}'

    ok, verdict = asyncio.run(AgentLoop(P()).validate(
        "open the page", [StepResult(0, "navigate", "https://x", "navigated to https://x")]))
    assert ok and verdict == "looks good"
    assert "GOAL: open the page" in seen["user"] and "navigated to https://x" in seen["user"]


def test_no_llm_without_assertion_gives_actionable_verdict():
    loop = AgentLoop(None)
    ok, verdict = asyncio.run(loop.validate("open the page", [StepResult(0, "navigate", "u", "ok")]))
    assert not ok and "no LLM" in verdict


def test_llm_call_budget_enforced():
    from autonoma.loop import BudgetExceeded, _BudgetedProvider

    class P:
        name = "p"

        async def complete(self, system, user, json_mode=False):
            return "{}"

    async def go():
        bp = _BudgetedProvider(P(), 2)
        await bp.complete("s", "u"); await bp.complete("s", "u")
        with pytest.raises(BudgetExceeded):
            await bp.complete("s", "u")
        assert bp.calls == 2
    asyncio.run(go())


def test_decide_next_finishes_when_budget_gone():
    class P:
        name = "p"

        async def complete(self, system, user, json_mode=False):
            return '{"action":"click","detail":"x"}'

    loop = AgentLoop(P(), max_llm_calls=1)
    first = asyncio.run(loop.decide_next("g", "obs", []))
    second = asyncio.run(loop.decide_next("g", "obs", []))
    assert first["action"] == "click" and second["action"] == "finish"


def test_issue_findings_severity():
    class B:
        issues = [{"type": "http_error", "message": "500 GET http://a/"},
                  {"type": "http_error", "message": "404 GET http://a/x"},
                  {"type": "js_exception", "message": "boom"}]
    f = AgentLoop._issue_findings(B(), [StepResult(2, "click", "x", "ok")])
    assert [x.severity for x in f] == ["high", "medium", "medium"]
    assert all(x.step_idx == 2 for x in f)
