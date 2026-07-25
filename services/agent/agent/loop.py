"""Agent loop: Planner -> Executor -> Validator -> Report.

Phase 2: accessibility-grounded observations, bounded per-step retries, evidence
capture (per-step screenshots + session video), human-approval gating on risky
steps, and structured findings (bugs) in the report.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field

from agent.providers.base import LLMProvider
from agent.risk import is_risky
from agent.codegen import _quote_attrs
from agent.tools.browser import BrowserTool

PLANNER_SYSTEM = (
    "You are a QA planner. Given a goal, output a JSON array of steps. "
    "Each step is an object: {\"action\": one of [navigate, click, type, read, assert], "
    "\"detail\": string}. "
    "For 'navigate', detail MUST be ONLY the absolute URL (starting with http:// or https://). "
    "For 'type', detail is 'css_selector = text to type'. "
    "For 'click', detail is a CSS selector or the visible text of the control. "
    "Always end with an 'assert' step whose detail states the CONCRETE expected "
    "text or a CSS selector to verify (e.g. \"title contains 'X'\" or \"class=foo\"). "
    "Output ONLY the JSON array, no prose, no explanation. "
    "Example - goal: open https://s.test/login, type alice in #user, type pw in #pass, "
    "click #go, verify Welcome -> "
    "[{\"action\":\"navigate\",\"detail\":\"https://s.test/login\"},"
    "{\"action\":\"type\",\"detail\":\"#user = alice\"},"
    "{\"action\":\"type\",\"detail\":\"#pass = pw\"},"
    "{\"action\":\"click\",\"detail\":\"#go\"},"
    "{\"action\":\"assert\",\"detail\":\"body contains Welcome\"}]"
)
VALIDATOR_SYSTEM = (
    "You are a QA validator. Given the goal and the observations, answer strictly as JSON: "
    "{\"passed\": true|false, \"verdict\": short explanation}."
)

_URL_RE = re.compile(r"https?://[^\s\"'<>]+")


def _extract_url(detail: str) -> str:
    m = _URL_RE.search(detail or "")
    return m.group(0) if m else (detail or "").strip()


@dataclass
class StepResult:
    idx: int
    action: str
    detail: str
    observation: str
    status: str = "ok"
    screenshot: str | None = None
    attempts: int = 1


@dataclass
class Finding:
    severity: str
    type: str
    message: str
    step_idx: int
    screenshot: str | None = None


@dataclass
class RunResult:
    passed: bool
    verdict: str
    steps: list[StepResult] = field(default_factory=list)
    video: str | None = None
    findings: list[Finding] = field(default_factory=list)


class AgentLoop:
    def __init__(self, provider: LLMProvider, max_retries: int = 1) -> None:
        self.provider = provider
        self.max_retries = max_retries

    async def plan(self, goal: str) -> list[dict]:
        raw = await self.provider.complete(PLANNER_SYSTEM, goal)
        try:
            start, end = raw.index("["), raw.rindex("]") + 1
            return json.loads(raw[start:end])
        except (ValueError, json.JSONDecodeError):
            return [{"action": "read", "detail": "inspect current page"}]

    async def _do(self, action: str, detail: str, browser: BrowserTool) -> str:
        if action == "navigate":
            return await browser.navigate(_extract_url(detail))
        if action == "click":
            return await browser.click(_quote_attrs(detail))
        if action == "type":
            sel, _, text = detail.partition("=")
            return await browser.type_text(_quote_attrs(sel.strip()), text.strip())
        return await browser.read()

    async def execute(self, steps: list[dict], browser: BrowserTool,
                      shots_dir: str | None = None, on_step=None,
                      approved: bool = False) -> list[StepResult]:
        results: list[StepResult] = []
        for i, step in enumerate(steps):
            action, detail = step.get("action", "read"), step.get("detail", "")
            if is_risky(action, detail) and not approved:
                results.append(StepResult(i, action, detail,
                                          "blocked: requires human approval", "blocked"))
                if on_step is not None:
                    await on_step({"idx": i, "action": action, "detail": detail, "status": "blocked"})
                continue
            obs, status, attempts = "", "ok", 0
            for attempt in range(1, self.max_retries + 2):
                attempts = attempt
                try:
                    obs = await self._do(action, detail, browser)
                    status = "ok"
                    break
                except Exception as exc:  # noqa: BLE001
                    obs, status = f"error: {exc}", "error"
            shot = None
            if shots_dir:
                try:
                    shot = os.path.join(shots_dir, f"step_{i:02d}.png")
                    await browser.screenshot(shot)
                except Exception:
                    shot = None
            sr = StepResult(i, action, detail, obs, status, shot, attempts)
            results.append(sr)
            if on_step is not None:
                await on_step({"idx": sr.idx, "action": sr.action, "detail": sr.detail,
                               "status": sr.status, "screenshot": sr.screenshot})
        return results

    @staticmethod
    def _findings(results: list[StepResult]) -> list[Finding]:
        out: list[Finding] = []
        for r in results:
            if r.status == "error":
                out.append(Finding("high", "step_error", r.observation[:300], r.idx, r.screenshot))
            elif r.status == "blocked":
                out.append(Finding("warning", "approval_required",
                                   f"Step '{r.action}' needs human approval: {r.detail}", r.idx, r.screenshot))
        return out

    async def validate(self, goal: str, results: list[StepResult]) -> tuple[bool, str]:
        if any(r.status == "blocked" for r in results):
            return False, "Blocked: one or more steps require human approval."
        obs = "\n".join(f"[{r.action}] {r.observation[:400]}" for r in results)
        raw = await self.provider.complete(VALIDATOR_SYSTEM, f"GOAL: {goal}\n\nOBSERVATIONS:\n{obs}")
        try:
            start, end = raw.index("{"), raw.rindex("}") + 1
            data = json.loads(raw[start:end])
            return bool(data.get("passed")), str(data.get("verdict", ""))
        except (ValueError, json.JSONDecodeError):
            return False, "validator could not parse a verdict"

    async def run(self, goal: str, artifacts_dir: str | None = None, on_step=None,
                  approved: bool = False) -> RunResult:
        shots_dir = None
        if artifacts_dir:
            shots_dir = os.path.join(artifacts_dir, "shots")
            os.makedirs(shots_dir, exist_ok=True)
        # Plan BEFORE opening the browser and validate AFTER closing it, so the
        # recorded video spans only the real browser interaction (no long blank
        # frames while the LLM is thinking).
        steps = await self.plan(goal)
        browser = BrowserTool()
        await browser.start(headless=True, video_dir=artifacts_dir)
        try:
            results = await self.execute(steps, browser, shots_dir, on_step, approved)
        finally:
            await browser.stop()
        passed, verdict = await self.validate(goal, results)
        if on_step is not None:
            await on_step({"event": "verdict", "passed": passed, "verdict": verdict})
        return RunResult(passed=passed, verdict=verdict, steps=results,
                         video=browser.video_path, findings=self._findings(results))
