import asyncio
import json

import httpx
import pytest

from autonoma import integrations as ig
from autonoma.config import config
from autonoma.loop import Finding


def F(sev, typ="http_error", msg="500 GET /x", idx=1):
    return Finding(sev, typ, msg, idx)


def test_signature_and_payload():
    body = b'{"a":1}'
    assert ig.sign(body, "s") == ig.sign(body, "s") and ig.sign(body, "s") != ig.sign(body, "t")
    p = ig.build_payload("r1", "login works", "failed", "boom", [F("high")])
    assert p["status"] == "failed" and p["findings"][0]["severity"] == "high"
    assert "failed" in p["text"]


def test_webhook_signed_and_retried(monkeypatch):
    monkeypatch.setattr(config, "webhook_url", "http://hook/x")
    monkeypatch.setattr(config, "webhook_secret", "sek")
    seen = []

    def handler(req):
        seen.append(req)
        return httpx.Response(500 if len(seen) == 1 else 200)

    asyncio.run(ig.send_webhook({"k": "v"}, transport=httpx.MockTransport(handler), base_delay=0))
    assert len(seen) == 2
    assert seen[-1].headers["x-autonoma-signature"] == ig.sign(seen[-1].content, "sek")


def test_webhook_noop_when_unconfigured(monkeypatch):
    monkeypatch.setattr(config, "webhook_url", "")
    asyncio.run(ig.send_webhook({"k": 1}))


def test_jira_selection_and_creation(monkeypatch):
    for k, v in dict(jira_base_url="http://jira", jira_email="e", jira_api_token="t",
                     jira_project_key="QA", jira_min_severity="high",
                     jira_max_issues_per_run=2).items():
        monkeypatch.setattr(config, k, v)
    findings = [F("low"), F("high", msg="a"), F("medium"), F("high", msg="b"), F("high", msg="c")]
    assert [f.message for f in ig.select_for_jira(findings)] == ["a", "b"]

    created = []

    def handler(req):
        created.append(json.loads(req.content))
        return httpx.Response(201, json={"key": f"QA-{len(created)}"})

    keys = asyncio.run(ig.create_jira_issues("r1", "goal", findings, transport=httpx.MockTransport(handler)))
    assert keys == ["QA-1", "QA-2"]
    assert created[0]["fields"]["project"]["key"] == "QA"
    assert "autonoma" in created[0]["fields"]["labels"]


def test_github_issues(monkeypatch):
    monkeypatch.setattr(config, "github_token", "ghp_x")
    monkeypatch.setattr(config, "github_repo", "me/app")
    monkeypatch.setattr(config, "github_min_severity", "high")
    monkeypatch.setattr(config, "github_max_issues_per_run", 1)
    sent = []

    def handler(req):
        sent.append(req)
        return httpx.Response(201, json={"html_url": "https://github.com/me/app/issues/1"})

    urls = asyncio.run(ig.create_github_issues("r1", "goal", [F("low"), F("high", msg="a"), F("high", msg="b")],
                                               transport=httpx.MockTransport(handler)))
    assert urls == ["https://github.com/me/app/issues/1"] and len(sent) == 1
    assert str(sent[0].url) == "https://api.github.com/repos/me/app/issues"
    assert sent[0].headers["authorization"] == "Bearer ghp_x"


def test_github_disabled_without_config(monkeypatch):
    monkeypatch.setattr(config, "github_token", "")
    assert asyncio.run(ig.create_github_issues("r", "g", [F("high")])) == []


def test_jira_disabled_without_config(monkeypatch):
    monkeypatch.setattr(config, "jira_base_url", "")
    assert asyncio.run(ig.create_jira_issues("r", "g", [F("high")])) == []


def test_dispatch_never_raises(monkeypatch):
    monkeypatch.setattr(config, "webhook_url", "http://127.0.0.1:1/none")

    async def boom(*a, **k):
        raise RuntimeError("down")
    monkeypatch.setattr(ig, "send_webhook", boom)
    asyncio.run(ig.dispatch("r", "g", "failed", "v", [F("high")]))
