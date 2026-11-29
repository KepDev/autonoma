"""Outbound integrations, fired when a run finishes. Strictly best-effort: a broken
webhook or Jira must never change a run's outcome.

  * Webhook  - POST JSON (Slack/Teams-friendly `text` + structured fields), signed with
               HMAC-SHA256 in `X-Autonoma-Signature` when WEBHOOK_SECRET is set.
  * Jira     - one issue per finding at/above JIRA_MIN_SEVERITY (capped per run).
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging

import httpx

from autonoma.config import config

log = logging.getLogger("autonoma.integrations")
SEVERITY = {"low": 0, "warning": 1, "medium": 2, "high": 3}


def run_link(run_id: str) -> str:
    return f"{config.public_url}/?run={run_id}" if config.public_url else f"run {run_id}"


def build_payload(run_id: str, prompt: str, status: str, verdict: str, findings: list) -> dict:
    icon = {"passed": "✅", "failed": "❌"}.get(status, "⚠️")
    return {
        "text": f"{icon} Autonoma run {status}: {prompt[:120]} - {verdict[:200]} ({run_link(run_id)})",
        "run_id": run_id, "status": status, "verdict": verdict, "prompt": prompt,
        "url": run_link(run_id),
        "findings": [{"severity": f.severity, "type": f.type, "message": f.message,
                      "step_idx": f.step_idx} for f in findings],
    }


def sign(body: bytes, secret: str) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


async def _post(url: str, *, content: bytes, headers: dict, auth=None,
                transport=None, base_delay: float = 1.0, attempts: int = 3) -> httpx.Response:
    last: Exception | None = None
    for n in range(attempts):
        try:
            async with httpx.AsyncClient(timeout=15, transport=transport) as client:
                r = await client.post(url, content=content, headers=headers, auth=auth)
            if r.status_code < 400:
                return r
            if r.status_code < 500 and r.status_code != 429:
                r.raise_for_status()
            last = httpx.HTTPStatusError("retryable", request=r.request, response=r)
        except httpx.TransportError as exc:
            last = exc
        if n < attempts - 1:
            await asyncio.sleep(base_delay * 2 ** n)
    raise last if last else RuntimeError("post failed")


async def send_webhook(payload: dict, transport=None, base_delay: float = 1.0) -> None:
    if not config.webhook_url:
        return
    body = json.dumps(payload, ensure_ascii=False).encode()
    headers = {"Content-Type": "application/json"}
    if config.webhook_secret:
        headers["X-Autonoma-Signature"] = sign(body, config.webhook_secret)
    await _post(config.webhook_url, content=body, headers=headers,
                transport=transport, base_delay=base_delay)


def jira_enabled() -> bool:
    return all((config.jira_base_url, config.jira_email, config.jira_api_token, config.jira_project_key))


def select_for_jira(findings: list) -> list:
    floor = SEVERITY.get(config.jira_min_severity, 3)
    picked = [f for f in findings if SEVERITY.get(f.severity, 0) >= floor]
    picked.sort(key=lambda f: -SEVERITY.get(f.severity, 0))
    return picked[: config.jira_max_issues_per_run]


def jira_issue_body(run_id: str, prompt: str, finding) -> dict:
    return {"fields": {
        "project": {"key": config.jira_project_key},
        "issuetype": {"name": "Bug"},
        "summary": f"[Autonoma] {finding.type}: {finding.message}"[:250].replace("\n", " "),
        "description": (f"Found by Autonoma during: {prompt}\n\nSeverity: {finding.severity}\n"
                        f"Step: {finding.step_idx + 1}\nDetails: {finding.message}\n\n"
                        f"Run: {run_link(run_id)}"),
        "labels": ["autonoma", finding.type],
    }}


async def create_jira_issues(run_id: str, prompt: str, findings: list, transport=None) -> list[str]:
    if not jira_enabled():
        return []
    keys: list[str] = []
    for f in select_for_jira(findings):
        body = json.dumps(jira_issue_body(run_id, prompt, f)).encode()
        r = await _post(f"{config.jira_base_url}/rest/api/2/issue", content=body,
                        headers={"Content-Type": "application/json"},
                        auth=(config.jira_email, config.jira_api_token),
                        transport=transport, base_delay=0 if transport else 1.0)
        keys.append(r.json().get("key", ""))
    return keys


def github_enabled() -> bool:
    return bool(config.github_token and "/" in config.github_repo)


async def create_github_issues(run_id: str, prompt: str, findings: list, transport=None) -> list[str]:
    """Open one GitHub issue per serious finding (free, no Jira/Azure needed)."""
    if not github_enabled():
        return []
    floor = SEVERITY.get(config.github_min_severity, 3)
    picked = sorted((f for f in findings if SEVERITY.get(f.severity, 0) >= floor),
                    key=lambda f: -SEVERITY.get(f.severity, 0))[: config.github_max_issues_per_run]
    urls: list[str] = []
    for f in picked:
        body = json.dumps({
            "title": f"[Autonoma] {f.type}: {f.message}"[:250].replace("\n", " "),
            "body": (f"Found by Autonoma during: {prompt}\n\n**Severity:** {f.severity}\n"
                     f"**Step:** {f.step_idx + 1}\n\n```\n{f.message}\n```\n\nRun: {run_link(run_id)}"),
            "labels": ["autonoma", "bug"],
        }).encode()
        r = await _post(f"https://api.github.com/repos/{config.github_repo}/issues", content=body,
                        headers={"Content-Type": "application/json",
                                 "Accept": "application/vnd.github+json",
                                 "Authorization": f"Bearer {config.github_token}",
                                 "X-GitHub-Api-Version": "2022-11-28"},
                        transport=transport, base_delay=0 if transport else 1.0)
        urls.append(r.json().get("html_url", ""))
    return urls


async def dispatch(run_id: str, prompt: str, status: str, verdict: str, findings: list) -> None:
    """Fire all configured integrations; swallow and log every failure."""
    for name, coro in (
        ("webhook", send_webhook(build_payload(run_id, prompt, status, verdict, findings))),
        ("jira", create_jira_issues(run_id, prompt, findings)),
        ("github", create_github_issues(run_id, prompt, findings)),
    ):
        try:
            await coro
        except Exception as exc:  # noqa: BLE001
            log.warning("%s integration failed for run %s: %s", name, run_id, exc)
