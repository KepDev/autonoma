"""Worker: consume jobs from Redis. Kinds: run (agent), verify (execute the
generated test), autofix (generate + auto-repair until the deterministic test
passes). Publishes live events on Redis channel `autonoma:run:<id>`."""
import asyncio
import json
import os

import redis.asyncio as aioredis

from autonoma import db
from autonoma import integrations
from autonoma.config import config
from autonoma.loop import CANCEL_VERDICT, AgentLoop
from autonoma.providers import get_provider
from autonoma import codegen
from autonoma.generator import from_structured
from autonoma.storage import get_storage

RUN_QUEUE = "autonoma:runs"
ARTIFACTS_ROOT = os.getenv("ARTIFACTS_DIR", "artifacts")


def _channel(run_id: str) -> str:
    return f"autonoma:run:{run_id}"


def _ref_for(local_path):
    storage = get_storage()
    if not local_path or not os.path.exists(local_path):
        return None
    rel = os.path.relpath(local_path, ARTIFACTS_ROOT).replace(os.sep, "/")
    if storage.name == "s3":
        try:
            return storage.put_file(local_path, rel)
        except Exception:  # noqa: BLE001
            return rel
    return rel


def _outcome(result) -> str:
    """Final run status for an AgentLoop result."""
    if getattr(result, "cancelled", False):
        return "cancelled"
    return "passed" if result.passed else "failed"


async def _execute_agent(conn, run_id, prompt, approved, publish, spec_steps=None) -> str:
    """Run the agent (NL prompt or a structured test case), persist everything.
    Returns the final status: passed | failed | cancelled."""
    await db.clear_artifacts(conn, run_id)
    artifacts_dir = os.path.join(ARTIFACTS_ROOT, run_id)
    os.makedirs(artifacts_dir, exist_ok=True)
    loop = AgentLoop(get_provider())
    preset = None
    goal = prompt
    if spec_steps:
        try:
            tc = json.loads(spec_steps)
            preset, base = from_structured(tc)
            goal = tc.get("name") or prompt
        except Exception as exc:  # noqa: BLE001
            print(f"[worker] bad spec_steps for {run_id}: {exc}")

    async def should_cancel() -> bool:
        return await db.is_cancel_requested(conn, run_id)

    result = await loop.run(goal, artifacts_dir=artifacts_dir, on_step=publish,
                            approved=approved, preset_steps=preset,
                            should_cancel=should_cancel)
    for s in result.steps:
        await db.add_step(conn, run_id, s.idx, s.action, s.detail,
                          s.observation, s.status, _ref_for(s.screenshot))
    for f in result.findings:
        await db.add_finding(conn, run_id, f.severity, f.type, f.message,
                             f.step_idx, _ref_for(f.screenshot))
    await db.set_video(conn, run_id, _ref_for(result.video))
    try:
        codegen.write_project(
            os.path.join(artifacts_dir, "playwright"), goal,
            [{"action": st.action, "detail": st.detail} for st in result.steps],
            result.verdict)
    except Exception as exc:  # noqa: BLE001
        print(f"[worker] codegen failed for {run_id}: {exc}")
    final = _outcome(result)
    await db.set_status(conn, run_id, final, result.verdict)
    if final != "cancelled":
        await integrations.dispatch(run_id, goal, final, result.verdict, result.findings)
    return final


async def _sh(proj, *cmd, timeout=300):
    pr = await asyncio.create_subprocess_exec(
        *cmd, cwd=proj, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    try:
        out, _ = await asyncio.wait_for(pr.communicate(), timeout=timeout)
    except asyncio.TimeoutError:
        pr.kill()
        return 1, "timed out"
    return pr.returncode, out.decode(errors="replace")


async def _run_generated_test(proj):
    """npm install + npx playwright test. Returns (rc, log)."""
    if not os.path.isdir(proj):
        return 2, "no project"
    rc, log = await _sh(proj, "npm", "install", "--no-audit", "--no-fund")
    if rc != 0:
        return rc, "npm install failed: " + log
    await _sh(proj, "npx", "--no-install", "playwright", "install", "chromium")
    return await _sh(proj, "npx", "--no-install", "playwright", "test", "--reporter=line")


async def handle(redis, run_id):
    conn = await db.connect()

    async def publish(event):
        await redis.publish(_channel(run_id), json.dumps(event))

    try:
        run = await db.get_run(conn, run_id)
        if run is None:
            return
        if run["status"] == "cancelled":      # cancelled while it sat in the queue
            await publish({"event": "status", "status": "cancelled", "verdict": CANCEL_VERDICT})
            print(f"[worker] run {run_id} skipped (cancelled before start)")
            return
        await db.set_status(conn, run_id, "running")
        await publish({"event": "status", "status": "running"})
        final = await _execute_agent(conn, run_id, run["prompt"], bool(run["approved"]), publish, run.get("spec_steps"))
        event = {"event": "status", "status": final}
        if final == "cancelled":
            event["verdict"] = CANCEL_VERDICT
        await publish(event)
        print(f"[worker] run {run_id} -> {final}")
    except Exception as exc:  # noqa: BLE001
        msg = f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__
        await db.set_status(conn, run_id, "error", msg)
        await publish({"event": "status", "status": "error", "verdict": msg})
        print(f"[worker] run {run_id} errored: {msg}")
    finally:
        await conn.close()


async def handle_verify(redis, run_id):
    conn = await db.connect()
    proj = os.path.join(ARTIFACTS_ROOT, run_id, "playwright")

    async def publish(event):
        await redis.publish(_channel(run_id), json.dumps(event))

    try:
        if not os.path.isdir(proj):
            await db.set_verify(conn, run_id, "no_project", "No generated project.")
            await publish({"event": "verify", "status": "no_project"})
            return
        await publish({"event": "verify", "status": "running"})
        rc, text = await _run_generated_test(proj)
        status = "passed" if rc == 0 else "failed"
        await db.set_verify(conn, run_id, status, text[-2000:])
        await publish({"event": "verify", "status": status})
        print(f"[worker] verify {run_id} -> {status} (rc={rc})")
    except Exception as exc:  # noqa: BLE001
        msg = f"{type(exc).__name__}: {exc}"
        await db.set_verify(conn, run_id, "failed", msg)
        await publish({"event": "verify", "status": "failed"})
        print(f"[worker] verify {run_id} errored: {msg}")
    finally:
        await conn.close()


async def handle_autofix(redis, run_id, max_attempts=3):
    """Generate + auto-repair: (re)generate a grounded Playwright test and run it;
    keep the FIRST attempt whose deterministic test passes. Only a verified-green
    test is delivered; otherwise the last attempt is reported honestly."""
    conn = await db.connect()
    proj = os.path.join(ARTIFACTS_ROOT, run_id, "playwright")

    async def publish(event):
        await redis.publish(_channel(run_id), json.dumps(event))

    try:
        run = await db.get_run(conn, run_id)
        if run is None:
            return
        await db.set_autofix(conn, run_id, "running", detail=None, attempts=0)
        await publish({"event": "autofix", "status": "running", "attempt": 0})
        final_log = ""
        for attempt in range(1, max_attempts + 1):
            await publish({"event": "autofix", "status": "running", "attempt": attempt})
            outcome = await _execute_agent(conn, run_id, run["prompt"], bool(run["approved"]), publish, run.get("spec_steps"))
            if outcome == "cancelled":
                await db.set_autofix(conn, run_id, "failed", detail="Cancelled by user.", attempts=attempt)
                await publish({"event": "autofix", "status": "failed", "attempt": attempt})
                print(f"[worker] autofix {run_id} -> cancelled")
                return
            rc, log = await _run_generated_test(proj)
            final_log = log
            print(f"[worker] autofix {run_id} attempt {attempt} -> rc={rc}")
            if rc == 0:
                await db.set_autofix(conn, run_id, "passed",
                                     detail=f"Green after {attempt} attempt(s).\n\n" + log[-1500:],
                                     attempts=attempt)
                await db.set_verify(conn, run_id, "passed", log[-2000:])
                await publish({"event": "autofix", "status": "passed", "attempt": attempt})
                print(f"[worker] autofix {run_id} -> passed on attempt {attempt}")
                return
            await db.set_autofix(conn, run_id, "running", attempts=attempt)
        await db.set_autofix(conn, run_id, "failed",
                             detail=f"No green test after {max_attempts} attempts.\n\n" + final_log[-1500:],
                             attempts=max_attempts)
        await publish({"event": "autofix", "status": "failed", "attempt": max_attempts})
        print(f"[worker] autofix {run_id} -> failed after {max_attempts}")
    except Exception as exc:  # noqa: BLE001
        msg = f"{type(exc).__name__}: {exc}"
        await db.set_autofix(conn, run_id, "failed", detail=msg)
        await publish({"event": "autofix", "status": "failed"})
        print(f"[worker] autofix {run_id} errored: {msg}")
    finally:
        await conn.close()


_HANDLERS = {"verify": handle_verify, "autofix": handle_autofix}


async def main():
    redis = aioredis.from_url(config.redis_url)
    print(f"[worker] up. provider={config.llm_provider} storage={get_storage().name}")
    while True:
        _, payload = await redis.blpop(RUN_QUEUE)
        msg = json.loads(payload)
        run_id, kind = msg["run_id"], msg.get("kind", "run")
        print(f"[worker] picked {kind} {run_id}")
        await _HANDLERS.get(kind, handle)(redis, run_id)


if __name__ == "__main__":
    asyncio.run(main())
