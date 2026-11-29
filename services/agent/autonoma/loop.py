"""Agent loop — grounded ReAct: observe the live page, decide ONE action, act,
repeat until the goal is done. Robust with small local models (Ollama JSON mode,
low temperature, no chain-of-thought, retries, deterministic assertions)."""
from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass, field

import httpx

from autonoma.config import config
from autonoma.providers.base import LLMProvider, LLMUnavailable, NullProvider
from autonoma.risk import is_risky
from autonoma.codegen import _quote_attrs, _expected_from_assert
from autonoma.tools.browser import BrowserTool
from autonoma.generator import build_steps

_PLAN_EXAMPLE = json.dumps({"steps": [
    {"action": "navigate", "detail": "https://s.test/login"},
    {"action": "type", "detail": "#user = alice"},
    {"action": "type", "detail": "#pass = secret"},
    {"action": "click", "detail": "#go"},
    {"action": "assert", "detail": "body contains Welcome"},
]})

PLANNER_SYSTEM = (
    "You are a QA planner. Output ONLY a JSON object with one key 'steps' whose "
    "value is an array of step objects (action, detail). Enter every field with a "
    "'type' step before clicking submit, and finish with an 'assert'. "
    "The following only shows the JSON shape: " + _PLAN_EXAMPLE
)
DECIDE_SYSTEM = (
    "You are a QA agent driving a web browser to accomplish a goal. You are given "
    "the goal, the CURRENT page (its accessible elements and text) and the actions "
    "already done. Decide the SINGLE next action and output ONLY a JSON object with "
    "keys 'action' and 'detail'. action is one of navigate, click, type, assert, finish. "
    "Ground your choice on elements actually present in the CURRENT page. "
    "For navigate, detail is the absolute URL. "
    "For type, detail is 'field = value' where field is the input's visible label or its css selector. "
    "For click, detail is the visible text of the button or link (or a css selector). "
    "For assert, detail is the exact text that proves the goal succeeded. "
    "Use finish once the goal is achieved. Prefer values/selectors written in the goal."
)
VALIDATOR_SYSTEM = (
    "You are a QA validator. Output ONLY a JSON object with keys 'passed' "
    "(true or false) and 'verdict' (a short explanation string)."
)

_URL_RE = re.compile(r"https?://[^\s\"'<>]+")
_ACTIONS = ("navigate", "click", "type", "assert")
_DECISIONS = ("navigate", "click", "type", "assert", "finish")


def _extract_url(detail: str) -> str:
    m = _URL_RE.search(detail or "")
    return m.group(0).rstrip(".,;:!?)]}'\"") if m else (detail or "").strip()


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


def _parse_decision(raw: str) -> dict:
    """Parse a single {'action','detail'} decision from the model output."""
    raw = (raw or "").strip()
    data = None
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        try:
            data = json.loads(raw[raw.index("{"): raw.rindex("}") + 1])
        except (ValueError, json.JSONDecodeError):
            return {}
    if isinstance(data, dict):
        return {"action": str(data.get("action", "")).strip().lower(),
                "detail": str(data.get("detail", "")).strip()}
    return {}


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
    cancelled: bool = False


CANCEL_VERDICT = "Cancelled by user"


class BudgetExceeded(Exception):
    pass


class _BudgetedProvider:
    """Counts LLM calls, enforces the per-run cap, and trips a circuit breaker when
    the LLM is missing/unreachable so the run falls back to deterministic logic
    instantly instead of waiting on timeouts."""

    def __init__(self, inner: LLMProvider | None, max_calls: int) -> None:
        self._inner = inner if inner is not None else NullProvider()
        self._max, self.calls, self.unavailable = max_calls, 0, False
        self.name = getattr(self._inner, "name", "llm")
        self.unavailable = isinstance(self._inner, NullProvider)

    async def complete(self, system: str, user: str, json_mode: bool = False) -> str:
        if self.unavailable:
            raise LLMUnavailable("LLM unavailable")
        if self._max > 0 and self.calls >= self._max:
            raise BudgetExceeded(f"LLM call budget of {self._max} reached")
        self.calls += 1
        try:
            return await self._inner.complete(system, user, json_mode=json_mode)
        except (httpx.ConnectError, httpx.ConnectTimeout, LLMUnavailable) as exc:
            self.unavailable = True
            raise LLMUnavailable(str(exc) or "LLM unreachable") from exc


class AgentLoop:
    def __init__(self, provider: LLMProvider, max_retries: int = 1,
                 timeout_s: float | None = None, max_llm_calls: int | None = None) -> None:
        self.provider = _BudgetedProvider(
            provider, config.max_llm_calls if max_llm_calls is None else max_llm_calls)
        self.max_retries = max_retries
        self.timeout_s = config.run_timeout_s if timeout_s is None else timeout_s

    async def plan(self, goal: str) -> list[dict]:
        """Legacy upfront plan (kept as a fallback / for tests)."""
        for _ in range(3):
            try:
                raw = await self.provider.complete(PLANNER_SYSTEM, goal, json_mode=True)
            except Exception:  # noqa: BLE001
                continue
            steps = _parse_steps(raw)
            if any(s.get("action") in _ACTIONS for s in steps):
                return steps
        return [{"action": "read", "detail": "inspect current page"}]

    async def decide_next(self, goal: str, observation: str, history: list[dict]) -> dict:
        """Grounded decision: pick the next action from the CURRENT page."""
        done = "\n".join(
            f"{i + 1}. {h['action']} {h['detail']} -> {h['status']}"
            for i, h in enumerate(history)
        ) or "(none yet)"
        user = (
            f"GOAL: {goal}\n\nCURRENT PAGE:\n{observation[:2500]}\n\n"
            f"ACTIONS ALREADY DONE:\n{done}\n\nWhat is the single next action?"
        )
        for _ in range(2):
            try:
                raw = await self.provider.complete(DECIDE_SYSTEM, user, json_mode=True)
            except Exception:  # noqa: BLE001
                continue
            d = _parse_decision(raw)
            if d.get("action") in _DECISIONS:
                return d
        return {"action": "finish", "detail": ""}

    async def _do(self, action: str, detail: str, browser: BrowserTool) -> tuple[str, str]:
        if action == "navigate":
            url = _extract_url(detail)
            return await browser.navigate(url), url
        if action == "click":
            resolved = await browser.click(_quote_attrs(detail))
            return f"clicked {resolved}", resolved
        if action == "type":
            if " = " in detail:
                sel, value = detail.rsplit(" = ", 1)
            else:
                sel, _, value = detail.partition("=")
            resolved = await browser.type_text(_quote_attrs(sel.strip()), value.strip())
            return "typed into " + resolved, resolved + " = " + value.strip()
        if action == "select":
            sel, _, opt = detail.partition(" = ")
            r = await browser.select_option(sel.strip(), opt.strip())
            return f"selected {opt.strip()}", f"{r} = {opt.strip()}"
        if action == "upload":
            sel, _, fp = detail.partition(" = ")
            r = await browser.set_files(sel.strip(), fp.strip())
            return f"uploaded {fp.strip()}", f"{r} = {fp.strip()}"
        if action == "check":
            r = await browser.check(_quote_attrs(detail), True)
            return f"checked {r}", r
        if action == "uncheck":
            r = await browser.check(_quote_attrs(detail), False)
            return f"unchecked {r}", r
        if action == "press":
            r = await browser.press(detail.strip() or "Enter")
            return f"pressed {r}", r
        return await browser.read(), detail

    async def _check_assert(self, action: str, detail: str, browser: BrowserTool) -> tuple[str, str]:
        """Deterministic check for typed assertions."""
        try:
            if action == "assert_url":
                ok = detail.lower() in (await browser.current_url()).lower()
                return (f"url contains {detail!r}" if ok else f"url does not contain {detail!r}", "ok" if ok else "failed")
            if action == "assert_title":
                ok = (detail or "").lower() in (await browser.title()).lower()
                return (f"title contains {detail!r}" if ok else f"title missing {detail!r}", "ok" if ok else "failed")
            st = await browser.element_state(detail)
            want = {"assert_visible": st["visible"], "assert_hidden": not st["visible"] and st["count"] >= 0,
                    "assert_enabled": st["enabled"], "assert_disabled": not st["enabled"],
                    "assert_checked": bool(st["checked"])}[action]
            return (f"{action} ok ({st})" if want else f"{action} failed ({st})", "ok" if want else "failed")
        except Exception as exc:  # noqa: BLE001
            return (f"error: {exc}", "error")

    async def _run_action(self, i: int, action: str, detail: str, browser: BrowserTool,
                          shots_dir: str | None, on_step, approved: bool) -> StepResult:
        if is_risky(action, detail) and not approved:
            sr = StepResult(i, action, detail, "blocked: requires human approval", "blocked")
        elif action == "assert":
            exp = _expected_from_assert(detail)
            try:
                txt = await browser.full_text()
            except Exception:  # noqa: BLE001
                txt = ""
            if exp and exp.lower() in txt.lower():
                obs, status = "assert passed: found " + repr(exp), "ok"
            elif exp:
                obs, status = "assert failed: expected " + repr(exp) + " not found", "failed"
            else:
                obs, status = txt[:800], "ok"
            sr = StepResult(i, action, detail, obs, status)
        elif action in ("assert_url", "assert_title", "assert_visible", "assert_hidden",
                        "assert_enabled", "assert_disabled", "assert_checked"):
            obs, status = await self._check_assert(action, detail, browser)
            sr = StepResult(i, action, detail, obs, status)
        else:
            obs, status, eff = "", "ok", detail
            for _ in range(self.max_retries + 1):
                try:
                    obs, eff = await self._do(action, detail, browser)
                    status = "ok"
                    break
                except Exception as exc:  # noqa: BLE001
                    obs, status = f"error: {exc}", "error"
            sr = StepResult(i, action, eff, obs, status)
        if shots_dir:
            try:
                sr.screenshot = os.path.join(shots_dir, f"step_{i:02d}.png")
                await browser.screenshot(sr.screenshot)
            except Exception:  # noqa: BLE001
                sr.screenshot = None
        if on_step is not None:
            await on_step({"idx": sr.idx, "action": sr.action, "detail": sr.detail,
                           "status": sr.status, "screenshot": sr.screenshot})
        return sr

    async def execute(self, steps: list[dict], browser: BrowserTool,
                      shots_dir: str | None = None, on_step=None,
                      approved: bool = False) -> list[StepResult]:
        results: list[StepResult] = []
        for i, step in enumerate(steps):
            results.append(await self._run_action(
                i, step.get("action", "read"), step.get("detail", ""),
                browser, shots_dir, on_step, approved))
        return results

    @staticmethod
    def _issue_findings(browser, results: list[StepResult]) -> list[Finding]:
        """Passive bug signals captured by the browser while the run executed."""
        severity = {"js_exception": "medium", "http_error": "medium", "console_error": "low",
                    "request_failed": "low", "blocked_navigation": "high"}
        idx = results[-1].idx if results else 0
        out: list[Finding] = []
        for issue in getattr(browser, "issues", []):
            sev = issue.get("severity") or severity.get(issue["type"], "low")
            if issue["type"] == "http_error" and issue["message"][:1] == "5":
                sev = "high"
            out.append(Finding(sev, issue["type"], issue["message"], idx))
        return out

    @staticmethod
    def _findings(results: list[StepResult]) -> list[Finding]:
        out: list[Finding] = []
        for r in results:
            if r.status == "error":
                out.append(Finding("high", "step_error", r.observation[:300], r.idx, r.screenshot))
            elif r.status == "failed":  # includes typed assert_* failures
                out.append(Finding("high", "assertion_failed", r.observation[:300], r.idx, r.screenshot))
            elif r.status == "blocked":
                out.append(Finding("warning", "approval_required",
                                   f"Step '{r.action}' needs human approval: {r.detail}", r.idx, r.screenshot))
        return out

    async def validate(self, goal: str, results: list[StepResult]) -> tuple[bool, str]:
        if any(r.status == "blocked" for r in results):
            return False, "Blocked: one or more steps require human approval."
        asserts = [r for r in results if r.action.startswith("assert")]
        errors = [r for r in results if r.status == "error"]
        if asserts:
            last = asserts[-1]
            if last.status != "ok":
                return False, last.observation
            if errors and all(e.idx > last.idx for e in errors):
                return False, "A step errored after the assertion: " + errors[0].observation[:150]
            return True, "Goal assertion passed."
        if self.provider.unavailable:
            return False, ("No assertion to verify and no LLM available. Add an explicit check "
                           "to the goal (e.g. 'verify the page contains <text>') or enable an LLM.")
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
                  approved: bool = False, max_steps: int = 12,
                  preset_steps: list[dict] | None = None,
                  should_cancel=None) -> RunResult:
        """Hybrid plan-then-repair.

        A single fast upfront plan (2 LLM calls) drives the run — practical even
        with a tiny local model on CPU. If a non-assert step ERRORS, the agent
        re-grounds JUST that step on the live page (one decide_next call) and
        retries, so imperfect selectors self-heal without ReAct's per-step cost.

        `should_cancel` is an optional async callable polled between steps; when it
        returns true the run stops gracefully (browser closed) and the result has
        cancelled=True / verdict 'Cancelled by user'.
        """
        cancelled = False
        run_deadline = time.monotonic() + self.timeout_s if self.timeout_s > 0 else None

        def over_budget() -> bool:
            return run_deadline is not None and time.monotonic() > run_deadline

        async def _stop_requested() -> bool:
            nonlocal cancelled
            if cancelled:
                return True
            if should_cancel is None:
                return False
            try:
                cancelled = bool(await should_cancel())
            except Exception:  # noqa: BLE001  a broken poller must never kill the run
                cancelled = False
            return cancelled

        shots_dir = None
        if artifacts_dir:
            shots_dir = os.path.join(artifacts_dir, "shots")
            os.makedirs(shots_dir, exist_ok=True)
        if await _stop_requested():
            return RunResult(passed=False, verdict=CANCEL_VERDICT, cancelled=True)
        browser = BrowserTool()
        await browser.start(headless=True, video_dir=artifacts_dir)
        results: list[StepResult] = []
        history: list[dict] = []

        try:
            # Intent-first: navigate, read the REAL form, and generate clean,
            # correctly-ordered steps with stable selectors. This is deterministic
            # and reliable; the LLM plan is only a fallback for non-form goals.
            steps = None
            if preset_steps is not None:
                # Structured input (e.g. a UnifyQA test case): use steps directly,
                # no NL parsing. Navigate the leading step, keep the rest.
                max_steps = max(max_steps, len(preset_steps) + 6)
                steps = []
                for st in preset_steps:
                    if st.get("action") == "navigate" and not results:
                        u = _extract_url(st.get("detail", ""))
                        nav = await self._run_action(len(results), "navigate", u,
                                                     browser, shots_dir, on_step, approved)
                        results.append(nav)
                        history.append({"action": "navigate", "detail": u, "status": nav.status})
                    else:
                        steps.append(st)
            else:
                first_url = _extract_url(goal)
                if first_url.startswith("http"):
                    nav = await self._run_action(len(results), "navigate", first_url,
                                                 browser, shots_dir, on_step, approved)
                    results.append(nav)
                    history.append({"action": "navigate", "detail": first_url, "status": nav.status})
                    try:
                        facts = await browser.page_facts()
                    except Exception:  # noqa: BLE001
                        facts = {"inputs": [], "submit": None}
                    clean = build_steps(goal, facts)
                    if clean:
                        steps = [st for st in clean if st.get("action") != "navigate"]
                if steps is None:
                    steps = await self.plan(goal)
            i = 0
            while i < len(steps):
                if len(results) >= max_steps or over_budget() or await _stop_requested():
                    break
                step = steps[i]; i += 1
                action, detail = step.get("action", "read"), step.get("detail", "")
                if action == "_freetext":
                    # A natural-language step inside a structured case: parse it
                    # against the CURRENT page and splice the resulting steps in.
                    try:
                        facts = await browser.page_facts()
                    except Exception:  # noqa: BLE001
                        facts = {"inputs": [], "submit": None}
                    sub = build_steps(detail, facts, autosubmit=False) or []
                    steps[i:i] = [st for st in sub if st.get("action") != "navigate"]
                    continue
                sr = await self._run_action(len(results), action, detail,
                                            browser, shots_dir, on_step, approved)
                # Self-heal: a failed non-assert step is re-grounded on the page.
                if sr.status == "error" and action != "assert":
                    try:
                        obs = await browser.read()
                    except Exception:  # noqa: BLE001
                        obs = ""
                    fix = await self.decide_next(goal, obs, history)
                    if fix.get("action") in _ACTIONS and (fix["action"], fix.get("detail", "")) != (action, detail):
                        sr = await self._run_action(len(results), fix["action"], fix.get("detail", ""),
                                                    browser, shots_dir, on_step, approved)
                results.append(sr)
                history.append({"action": sr.action, "detail": sr.detail, "status": sr.status})

            # Grounded recovery: if the plan finished without a passing assertion
            # (e.g. the model dropped a step), re-observe the page and let the
            # agent take a few corrective actions until an assertion passes.
            goal_exp = _expected_from_assert(goal)

            async def _goal_met() -> bool:
                a = [r for r in results if r.action.startswith("assert")]
                if a and a[-1].status == "ok":
                    return True
                if not goal_exp:
                    return False
                try:
                    txt = await browser.full_text()
                except Exception:  # noqa: BLE001
                    return False
                return goal_exp.lower() in txt.lower()

            budget = 3
            deadline = time.monotonic() + 60  # cap recovery wall-clock
            while (not cancelled and budget > 0 and len(results) < max_steps
                   and time.monotonic() < deadline and not over_budget()
                   and not await _stop_requested()
                   and not await _goal_met()):
                budget -= 1
                try:
                    obs = await browser.read()
                except Exception:  # noqa: BLE001
                    obs = ""
                decision = await self.decide_next(goal, obs, history)
                action, detail = decision.get("action", "finish"), decision.get("detail", "")
                if action == "finish" or (history and (action, detail) == (history[-1]["action"], history[-1]["detail"])):
                    break
                sr = await self._run_action(len(results), action, detail,
                                            browser, shots_dir, on_step, approved)
                results.append(sr)
                history.append({"action": sr.action, "detail": sr.detail, "status": sr.status})
            # Record the recovery outcome as a fresh, authoritative assertion.
            if (not cancelled and goal_exp and await _goal_met()
                    and (not results or results[-1].action != "assert" or results[-1].status != "ok")):
                results.append(await self._run_action(
                    len(results), "assert", "body contains " + goal_exp,
                    browser, shots_dir, on_step, approved))
            audit = getattr(browser, "audit_a11y", None)
            if config.a11y_check and audit is not None and not cancelled:
                try:
                    await audit()
                except Exception:  # noqa: BLE001  an audit must never fail the run
                    pass
        finally:
            await browser.stop()
        if cancelled:
            if on_step is not None:
                await on_step({"event": "verdict", "passed": False, "verdict": CANCEL_VERDICT})
            return RunResult(passed=False, verdict=CANCEL_VERDICT, steps=results,
                             video=browser.video_path,
                             findings=self._findings(results) + self._issue_findings(browser, results),
                             cancelled=True)
        passed, verdict = await self.validate(goal, results)
        findings = self._findings(results) + self._issue_findings(browser, results)
        exhausted = over_budget() or (self.provider._max > 0 and self.provider.calls >= self.provider._max)
        if exhausted and not passed:
            verdict = f"Run budget exhausted ({self.provider.calls} LLM calls, limit {self.timeout_s}s): {verdict}"
            findings.append(Finding("warning", "budget_exceeded", verdict[:300],
                                    results[-1].idx if results else 0))
        if on_step is not None:
            await on_step({"event": "verdict", "passed": passed, "verdict": verdict})
        return RunResult(passed=passed, verdict=verdict, steps=results,
                         video=browser.video_path, findings=findings)
