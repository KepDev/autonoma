"""Agent loop skeleton: Planner -> Executor -> Validator -> Report.

This is the MVP scaffold. The Planner asks the LLM for a JSON plan; the Executor
runs each step through the browser tool; the Validator asks the LLM whether the
goal was met. Real grounding, retries and memory are the next steps.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from agent.providers.base import LLMProvider
from agent.tools.browser import BrowserTool

PLANNER_SYSTEM = (
    "You are a QA planner. Given a goal, output a JSON array of steps. "
    "Each step is an object: {\"action\": one of [navigate, click, type, read, assert], "
    "\"detail\": string}. "
    "For 'navigate', detail MUST be ONLY the absolute URL (starting with http:// or https://), "
    "nothing else. For 'type', detail is 'css_selector = text to type'. "
    "Output ONLY the JSON array, no prose, no explanation."
)
VALIDATOR_SYSTEM = (
    "You are a QA validator. Given the goal and the observations, answer strictly as JSON: "
    "{\"passed\": true|false, \"verdict\": short explanation}."
)

_URL_RE = re.compile(r"https?://[^\s\"'<>]+")


def _extract_url(detail: str) -> str:
    """Pull the first absolute URL out of a possibly chatty detail string."""
    m = _URL_RE.search(detail or "")
    return m.group(0) if m else (detail or "").strip()


@dataclass
class StepResult:
    idx: int
    action: str
    detail: str
    observation: str
    status: str = "ok"


@dataclass
class RunResult:
    passed: bool
    verdict: str
    steps: list[StepResult] = field(default_factory=list)


class AgentLoop:
    def __init__(self, provider: LLMProvider) -> None:
        self.provider = provider

    async def plan(self, goal: str) -> list[dict]:
        raw = await self.provider.complete(PLANNER_SYSTEM, goal)
        try:
            start, end = raw.index("["), raw.rindex("]") + 1
            return json.loads(raw[start:end])
        except (ValueError, json.JSONDecodeError):
            # Fallback: a single read step so the run still produces something.
            return [{"action": "read", "detail": "inspect current page"}]

    async def execute(self, steps: list[dict], browser: BrowserTool) -> list[StepResult]:
        results: list[StepResult] = []
        for i, step in enumerate(steps):
            action, detail = step.get("action", "read"), step.get("detail", "")
            try:
                if action == "navigate":
                    obs = await browser.navigate(_extract_url(detail))
                elif action == "click":
                    obs = await browser.click(detail)
                elif action == "type":
                    sel, _, text = detail.partition("=")
                    obs = await browser.type_text(sel.strip(), text.strip())
                elif action == "read":
                    obs = await browser.read()
                else:  # assert / unknown -> observe
                    obs = await browser.read()
                results.append(StepResult(i, action, detail, obs))
            except Exception as exc:  # noqa: BLE001  keep the run alive, record failure
                results.append(StepResult(i, action, detail, f"error: {exc}", status="error"))
        return results

    async def validate(self, goal: str, results: list[StepResult]) -> tuple[bool, str]:
        obs = "\n".join(f"[{r.action}] {r.observation[:300]}" for r in results)
        raw = await self.provider.complete(VALIDATOR_SYSTEM, f"GOAL: {goal}\n\nOBSERVATIONS:\n{obs}")
        try:
            start, end = raw.index("{"), raw.rindex("}") + 1
            data = json.loads(raw[start:end])
            return bool(data.get("passed")), str(data.get("verdict", ""))
        except (ValueError, json.JSONDecodeError):
            return False, "validator could not parse a verdict"

    async def run(self, goal: str) -> RunResult:
        browser = BrowserTool()
        await browser.start(headless=True)
        try:
            steps = await self.plan(goal)
            results = await self.execute(steps, browser)
            passed, verdict = await self.validate(goal, results)
            return RunResult(passed=passed, verdict=verdict, steps=results)
        finally:
            await browser.stop()
