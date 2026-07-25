"""Agent loop: Planner -> Executor -> Validator -> Report.

Planning is robust with small local models: it uses the provider's JSON mode
(Ollama `format: json`), a low temperature, disables chain-of-thought, and
retries a few times so a tiny model reliably emits a usable multi-step plan.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field

from agent.providers.base import LLMProvider
from agent.risk import is_risky
from agent.codegen import _quote_attrs, _expected_from_assert
from agent.tools.browser import BrowserTool

_PLAN_EXAMPLE = json.dumps({"steps": [
    {"action": "navigate", "detail": "https://s.test/login"},
    {"action": "type", "detail": "#user = alice"},
    {"action": "type", "detail": "#pass = pw"},
    {"action": "click", "detail": "#go"},
    {"action": "assert", "detail": "body contains Welcome"},
]})

PLANNER_SYSTEM = (
    "You are a QA planner. Output ONLY a JSON object with one key 'steps' whose "
    "value is an array of step objects. Each step has 'action' (one of navigate, "
    "click, type, assert) and 'detail' (a string). "
    "For navigate, detail is ONLY the absolute URL (starting with http:// or https://). "
    "For type, detail is 'css_selector = text to type'. "
    "For click, detail is a CSS selector or the visible text of the control. "
    "Always finish with an assert step whose detail names the CONCRETE expected text "
    "(e.g. body contains Welcome) or a selector to verify. "
    "IMPORTANT: use the EXACT urls, css selectors and values written in the goal; "
    "never invent selectors. The following only shows the JSON shape, do NOT reuse "
    "its selectors: " + _PLAN_EXAMPLE
)
VALIDATOR_SYSTEM = (
    "You are a QA validator. Output ONLY a JSON object with keys 'passed' "
    "(true or false) and 'verdict' (a short explanation string)."
)

_URL_RE = re.compile(r"https?://[^\s\"'<>]+")
_ACTIONS = ("navigate", "click", "type", "assert")


def _extract_url(detail: str) -> str:
    m = _URL_RE.search(detail or "")
    return m.group(0) if m else (detail or "").strip()


def _parse_steps(raw: str) -> list[dict]:
    """Parse a plan: a {'steps': [...]} object or a bare array, salvaged if needed."""
    raw = (raw or "").strip()
    data = None
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        for open_c, close_c in (("{", "}"), ("[", "]")):
            try:
                data = json.loads(raw[raw.index(open_c): raw.rindex(close_c) + 1])
                break
            except (ValueError, json.JSONDecodeError):
                data = None
    if isinstance(data, dict):
        steps = data.get("steps")
        return steps if isinstance(steps, list) else []
    if isinstance(data, list):
        return data
    return []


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
        """Ask the model for a JSON plan; retry until it yields real steps."""
        for _ in range(3):
            try:
                raw = await self.provider.complete(PLANNER_SYSTEM, goal, json_mode=True)
            except Exception:  # noqa: BLE001
                continue
            steps = _parse_steps(raw)
            if any(s.get("action") in _ACTIONS for s in steps):
                return steps
        return [{"action": "read", "detail": "inspect current page"}]

    async def _do(self, action: str, detail: str, browser: BrowserTool) -> tuple[str, str]:
        """Run one step. Returns (observation, effective_detail) where
        effective_detail is the concrete selector/URL that actually worked, so
        the generated Playwright test replays a valid selector."""
        if action == "navigate":
            url = _extract_url(detail)
            return await browser.navigate(url), url
        if action == "click":
            resolved = await browser.click(_quote_attrs(detail))
            return f"clicked {resolved}", resolved
        if action == "type":
            sel, _, text = detail.partition("=")
            sel = _quote_attrs(sel.strip())
            obs = await browser.type_text(sel, text.strip())
            return obs, f"{sel} = {text.strip()}"
        return await browser.read(), detail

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
            if action == "assert":
                exp = _expected_from_assert(detail)
                try:
                    txt = await browser.full_text()
                except Exception:
                    txt = ""
                if exp and exp.lower() in txt.lower():
                    obs, status = "assert passed: found " + repr(exp), "ok"
                elif exp:
                    obs, status = "assert failed: expected " + repr(exp) + " not found", "failed"
                else:
                    obs, status = txt[:800], "ok"
                shot = None
                if shots_dir:
                    try:
                        shot = os.path.join(shots_dir, f"step_{i:02d}.png")
                        await browser.screenshot(shot)
                    except Exception:
                        shot = None
                sr = StepResult(i, action, detail, obs, status, shot, 1)
                results.append(sr)
                if on_step is not None:
                    await on_step({"idx": sr.idx, "action": sr.action, "detail": sr.detail,
                                   "status": sr.status, "screenshot": sr.screenshot})
                continue
            obs, status, attempts, eff = "", "ok", 0, detail
            for attempt in range(1, self.max_retries + 2):
                attempts = attempt
                try:
                    obs, eff = await self._do(action, detail, browser)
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
            sr = StepResult(i, action, eff, obs, status, shot, attempts)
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
            elif r.status == "failed":
                out.append(Finding("high", "assertion_failed", r.observation[:300], r.idx, r.screenshot))
            elif r.status == "blocked":
                out.append(Finding("warning", "approval_required",
                                   f"Step '{r.action}' needs human approval: {r.detail}", r.idx, r.screenshot))
        return out

    async def validate(self, goal: str, results: list[StepResult]) -> tuple[bool, str]:
        if any(r.status == "blocked" for r in results):
            return False, "Blocked: one or more steps require human approval."
        asserts = [r for r in results if r.action == "assert"]
        errors = [r for r in results if r.status == "error"]
        if asserts:
            failed = [r for r in asserts if r.status != "ok"]
            if failed:
                return False, failed[0].observation
            if errors:
                return False, "A step errored before the assertion: " + errors[0].observation[:150]
            return True, "All assertions passed."
        obs = "\n".join(f"[{r.action}] {r.observation[:400]}" for r in results)
        prompt = f"GOAL: {goal}\n\nOBSERVATIONS:\n{obs}"
        for _ in range(2):
            try:
                raw = await self.provider.complete(VALIDATOR_SYSTEM, prompt, json_mode=True)
                data = json.loads((raw or "").strip())
                return bool(data.get("passed")), str(data.get("verdict", ""))
            except Exception:  # noqa: BLE001
                continue
        return False, "validator could not parse a verdict"

    async def run(self, goal: str, artifacts_dir: str | None = None, on_step=None,
                  approved: bool = False) -> RunResult:
        shots_dir = None
        if artifacts_dir:
            shots_dir = os.path.join(artifacts_dir, "shots")
            os.makedirs(shots_dir, exist_ok=True)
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
