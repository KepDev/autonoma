"""Cancellation: AgentLoop.run honours should_cancel; the worker records 'cancelled'.

No real browser / DB / Redis: BrowserTool and the db layer are stubbed.
"""
import asyncio
import sys
import types
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from autonoma import loop as loop_mod  # noqa: E402
from autonoma.loop import CANCEL_VERDICT, AgentLoop, RunResult  # noqa: E402


class FakeBrowser:
    instances: list["FakeBrowser"] = []

    def __init__(self):
        self.started = False
        self.stopped = False
        self.video_path = None
        self.actions: list[tuple] = []
        FakeBrowser.instances.append(self)

    async def start(self, headless=True, video_dir=None):
        self.started = True

    async def stop(self):
        self.stopped = True

    async def navigate(self, url):
        self.actions.append(("navigate", url))
        return "navigated"

    async def click(self, target):
        self.actions.append(("click", target))
        return target

    async def read(self):
        return "page text"

    async def full_text(self):
        return "Welcome home"

    async def screenshot(self, path):
        return path

    async def page_facts(self):
        return {"inputs": [], "submit": None}


class CountingProvider:
    def __init__(self):
        self.calls = 0

    async def complete(self, system, user, json_mode=False):
        self.calls += 1
        return '{"action": "click", "detail": "#never"}'


@pytest.fixture(autouse=True)
def fake_browser(monkeypatch):
    FakeBrowser.instances = []
    monkeypatch.setattr(loop_mod, "BrowserTool", FakeBrowser)


def _run(coro):
    return asyncio.run(coro)


def _clicks(n, with_assert=False):
    steps = [{"action": "click", "detail": f"#b{i}"} for i in range(n)]
    if with_assert:
        steps.append({"action": "assert", "detail": "body contains Welcome"})
    return steps


def test_no_cancel_runs_to_completion():
    res = _run(AgentLoop(CountingProvider()).run("goal", preset_steps=_clicks(3, True)))
    assert res.cancelled is False and res.passed is True and len(res.steps) == 4
    assert FakeBrowser.instances[0].stopped is True


def test_cancel_between_steps_stops_gracefully():
    polls = {"n": 0}
    events = []

    async def should_cancel():
        polls["n"] += 1
        return polls["n"] >= 4          # 1 pre-start poll + 2 steps done -> stop before step 3

    async def on_step(ev):
        events.append(ev)

    res = _run(AgentLoop(CountingProvider()).run(
        "goal", preset_steps=_clicks(6, True), on_step=on_step, should_cancel=should_cancel))
    assert res.cancelled is True and res.passed is False
    assert res.verdict == CANCEL_VERDICT == "Cancelled by user"
    assert 0 < len(res.steps) < 7
    assert FakeBrowser.instances[0].stopped is True              # browser always closed
    assert events[-1] == {"event": "verdict", "passed": False, "verdict": CANCEL_VERDICT}


def test_cancel_before_start_never_opens_browser():
    async def always():
        return True

    res = _run(AgentLoop(CountingProvider()).run("goal", preset_steps=_clicks(2), should_cancel=always))
    assert res.cancelled is True and res.steps == []
    assert FakeBrowser.instances == []


def test_cancel_during_recovery_loop_skips_llm_recovery():
    # No assertion in the plan -> the recovery loop would normally ask the LLM.
    provider = CountingProvider()
    polls = {"n": 0}

    async def should_cancel():
        polls["n"] += 1
        return polls["n"] >= 4          # pre-start + 2 step checks pass, recovery check cancels

    res = _run(AgentLoop(provider).run("goal", preset_steps=_clicks(2), should_cancel=should_cancel))
    assert res.cancelled is True and len(res.steps) == 2
    assert provider.calls == 0                                    # no decide/validate LLM calls
    assert FakeBrowser.instances[0].stopped is True


def test_failing_poller_does_not_kill_the_run():
    async def boom():
        raise RuntimeError("db down")

    res = _run(AgentLoop(CountingProvider()).run("goal", preset_steps=_clicks(2, True), should_cancel=boom))
    assert res.cancelled is False and res.passed is True


# ---------------------------------------------------------------- worker

@pytest.fixture
def worker(monkeypatch):
    """Import autonoma.worker with asyncpg stubbed (not installed in the test env)."""
    if "asyncpg" not in sys.modules:
        try:
            import asyncpg  # noqa: F401
        except ImportError:
            fake = types.ModuleType("asyncpg")
            fake.Connection = object
            fake.Record = dict
            monkeypatch.setitem(sys.modules, "asyncpg", fake)
    sys.modules.pop("autonoma.db", None)
    sys.modules.pop("autonoma.worker", None)
    import autonoma.worker as w
    return w


class FakeRow(dict):
    pass


def test_outcome_mapping(worker):
    assert worker._outcome(RunResult(True, "ok")) == "passed"
    assert worker._outcome(RunResult(False, "no")) == "failed"
    assert worker._outcome(RunResult(False, CANCEL_VERDICT, cancelled=True)) == "cancelled"


def test_db_is_cancel_requested(worker):
    class Conn:
        def __init__(self, row):
            self.row = row

        async def fetchrow(self, sql, *a):
            return self.row

    chk = worker.db.is_cancel_requested
    assert _run(chk(Conn({"cancel_requested": True}), "r")) is True
    assert _run(chk(Conn({"cancel_requested": False}), "r")) is False
    assert _run(chk(Conn({"cancel_requested": None}), "r")) is False
    assert _run(chk(Conn(None), "r")) is True                    # deleted run: stop


def _patch_worker(worker, monkeypatch, tmp_path, run_row, result):
    calls = {"status": [], "published": [], "steps": 0}

    class Conn:
        async def close(self):
            pass

    async def connect():
        return Conn()

    async def get_run(conn, rid):
        return run_row

    async def set_status(conn, rid, status, verdict=None):
        calls["status"].append((status, verdict))

    async def noop(*a, **k):
        return None

    async def add_step(*a, **k):
        calls["steps"] += 1

    async def is_cancel(conn, rid):
        return True

    class FakeLoop:
        def __init__(self, provider):
            pass

        async def run(self, goal, **kw):
            calls["should_cancel"] = await kw["should_cancel"]()
            return result

    class Redis:
        async def publish(self, channel, payload):
            calls["published"].append(payload)

    monkeypatch.setattr(worker, "ARTIFACTS_ROOT", str(tmp_path))
    monkeypatch.setattr(worker.db, "connect", connect)
    monkeypatch.setattr(worker.db, "get_run", get_run)
    monkeypatch.setattr(worker.db, "set_status", set_status)
    monkeypatch.setattr(worker.db, "clear_artifacts", noop)
    monkeypatch.setattr(worker.db, "add_step", add_step)
    monkeypatch.setattr(worker.db, "add_finding", noop)
    monkeypatch.setattr(worker.db, "set_video", noop)
    monkeypatch.setattr(worker.db, "is_cancel_requested", is_cancel)
    monkeypatch.setattr(worker, "AgentLoop", FakeLoop)
    monkeypatch.setattr(worker, "get_provider", lambda: None)
    monkeypatch.setattr(worker.codegen, "write_project", lambda *a, **k: None)
    return calls, Redis()


def test_worker_marks_cancelled_run(worker, monkeypatch, tmp_path):
    row = FakeRow(id="r1", prompt="p", status="running", approved=False, spec_steps=None, cancel_requested=True)
    result = RunResult(False, CANCEL_VERDICT, steps=[loop_mod.StepResult(0, "click", "#a", "ok")], cancelled=True)
    calls, redis = _patch_worker(worker, monkeypatch, tmp_path, row, result)
    _run(worker.handle(redis, "r1"))
    assert calls["should_cancel"] is True                          # worker wires the DB poller in
    assert calls["status"][0] == ("running", None)
    assert calls["status"][-1] == ("cancelled", "Cancelled by user")
    assert calls["steps"] == 1                                    # partial progress is kept
    assert '"status": "cancelled"' in calls["published"][-1]


def test_worker_skips_run_cancelled_while_queued(worker, monkeypatch, tmp_path):
    row = FakeRow(id="r2", prompt="p", status="cancelled", approved=False, spec_steps=None, cancel_requested=True)
    calls, redis = _patch_worker(worker, monkeypatch, tmp_path, row, RunResult(True, "x"))
    _run(worker.handle(redis, "r2"))
    assert calls["status"] == []                                   # never flipped to running
    assert "should_cancel" not in calls                           # agent never started
    assert '"status": "cancelled"' in calls["published"][-1]


def test_worker_error_path_still_sets_error(worker, monkeypatch, tmp_path):
    row = FakeRow(id="r3", prompt="p", status="queued", approved=False, spec_steps=None, cancel_requested=False)
    calls, redis = _patch_worker(worker, monkeypatch, tmp_path, row, RunResult(True, "x"))

    class Boom:
        def __init__(self, provider):
            pass

        async def run(self, *a, **k):
            raise RuntimeError("kaboom")

    monkeypatch.setattr(worker, "AgentLoop", Boom)
    _run(worker.handle(redis, "r3"))
    assert calls["status"][-1][0] == "error" and "kaboom" in calls["status"][-1][1]
