"""Agent loop: Planner -> Executor -> Validator -> Report.

Phase 2: accessibility-grounded observations, bounded per-step retries, and
evidence capture (per-step screenshots + a full session video).
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field

from agent.providers.base import LLMProvider
from agent.tools.browser import BrowserTool

PLANNER_SYSTEM = (
    "You are a QA planner. Given a goal, output a JSON array of steps. "
    "Each step is an object: {\"action\": one of [navigate, click, type, read, assert], "
    "\"detail\": string}. "
    "For 'navigate', detail MUST be ONLY the absolute URL (starting with http:// or https://). "
    "For 'type', detail is 'css_selector = text to type'. "
    "For 'click', detail is a CSS selector or the visible text of the control. "
    "Output ONLY the JSON array, no prose, no explanation."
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
class RunResult:
    passed: bool
    verdict: str
    steps: list[StepResult] = field(default_factory=list)
    video: str | None = None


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
            return await browser.click(detail)
        if action == "type":
            sel, _, text = detail.partition("=")
            return await browser.type_text(sel.strip(), text.strip())
        # read / assert / unknown -> observe
        return await browser.read()

    async def execute(self, steps: list[dict], browser: BrowserTool,
                      shots_dir: str | None = None, on_step=None) -> list[StepResult]:
        results: list[StepResult] = []
        for i, step in enumerate(steps):
            action, detail = step.get("action", "read"), step.get("detail", "")
            obs, status, attempts = "", "ok", 0
            for attempt in range(1, self.max_retries + 2):  # 1 try + N retries
                attempts = attempt
                try:
                    obs = await self._do(action, detail, browser)
                    status = "ok"
                    break
                except Exception as exc:  # noqa: BLE001  keep the run alive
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

    async def validate(self, goal: str, results: list[StepResult]) -> tuple[bool, str]:
        obs = "\n".join(f"[{r.action}] {r.observation[:400]}" for r in results)
        raw = await self.provider.complete(VALIDATOR_SYSTEM, f"GOAL: {goal}\n\nOBSERVATIONS:\n{obs}")
        try:
            start, end = raw.index("{"), raw.rindex("}") + 1
            data = json.loads(raw[start:end])
            return bool(data.get("passed")), str(data.get("verdict", ""))
        except (ValueError, json.JSONDecodeError):
            return False, "validator could not parse a verdict"

    async def run(self, goal: str, artifacts_dir: str | None = None, on_step=None) -> RunResult:
        shots_dir = None
        if artifacts_dir:
            shots_dir = os.path.join(artifacts_dir, "shots")
            os.makedirs(shots_dir, exist_ok=True)
        browser = BrowserTool()
        await browser.start(headless=True, video_dir=artifacts_dir)
        try:
            steps = await self.plan(goal)
            results = await self.execute(steps, browser, shots_dir, on_step)
            passed, verdict = await self.validate(goal, results)
            if on_step is not None:
                await on_step({"event": "verdict", "passed": passed, "verdict": verdict})
        finally:
            await browser.stop()
        return RunResult(passed=passed, verdict=verdict, steps=results, video=browser.video_path)
