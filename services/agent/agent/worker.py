"""Worker: consume runs from Redis, drive the agent loop, upload evidence, persist.

Publishes live step events on Redis channel `autonoma:run:<id>` for the API's
WebSocket relay. Evidence is uploaded via the storage backend (local or S3/R2).
"""
import asyncio
import json
import os
import shutil

import redis.asyncio as aioredis

from agent import db
from agent.config import config
from agent.loop import AgentLoop
from agent.providers import get_provider
from agent import codegen
from agent.storage import get_storage

RUN_QUEUE = "autonoma:runs"
ARTIFACTS_ROOT = os.getenv("ARTIFACTS_DIR", "artifacts")


def _channel(run_id: str) -> str:
    return f"autonoma:run:{run_id}"


async def handle(redis: aioredis.Redis, run_id: str) -> None:
    conn = await db.connect()
    storage = get_storage()

    async def publish(event: dict) -> None:
        await redis.publish(_channel(run_id), json.dumps(event))

    def ref_for(local_path: str | None) -> str | None:
        """Return a portable reference the API can serve: an S3 URI when a bucket
        is configured, otherwise the path relative to the shared artifacts root."""
        if not local_path or not os.path.exists(local_path):
            return None
        rel = os.path.relpath(local_path, ARTIFACTS_ROOT).replace(os.sep, "/")
        if storage.name == "s3":
            try:
                return storage.put_file(local_path, rel)
            except Exception:
                return rel
        return rel

    try:
        run = await db.get_run(conn, run_id)
        if run is None:
            return
        await db.set_status(conn, run_id, "running")
        await db.clear_artifacts(conn, run_id)  # idempotent re-runs (approval flow)
        await publish({"event": "status", "status": "running"})
        artifacts_dir = os.path.join(ARTIFACTS_ROOT, run_id)
        os.makedirs(artifacts_dir, exist_ok=True)

        loop = AgentLoop(get_provider())
        result = await loop.run(run["prompt"], artifacts_dir=artifacts_dir,
                                on_step=publish, approved=bool(run["approved"]))

        for s in result.steps:
            shot_ref = ref_for(s.screenshot)
            await db.add_step(conn, run_id, s.idx, s.action, s.detail,
                              s.observation, s.status, shot_ref)
        for f in result.findings:
            shot_ref = ref_for(f.screenshot)
            await db.add_finding(conn, run_id, f.severity, f.type, f.message, f.step_idx, shot_ref)
        await db.set_video(conn, run_id, ref_for(result.video))
        # Emit a maintainable Playwright project replaying this run.
        try:
            codegen.write_project(
                os.path.join(artifacts_dir, "playwright"), run["prompt"],
                [{"action": st.action, "detail": st.detail} for st in result.steps],
                result.verdict)
        except Exception as exc:  # noqa: BLE001
            print(f"[worker] codegen failed for {run_id}: {exc}")

        final = "passed" if result.passed else "failed"
        await db.set_status(conn, run_id, final, result.verdict)
        await publish({"event": "status", "status": final, "verdict": result.verdict,
                       "findings": len(result.findings)})
        print(f"[worker] run {run_id} -> {final} ({len(result.findings)} findings): {result.verdict}")
    except Exception as exc:  # noqa: BLE001
        msg = f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__
        await db.set_status(conn, run_id, "error", msg)
        await publish({"event": "status", "status": "error", "verdict": msg})
        print(f"[worker] run {run_id} errored: {msg}")
    finally:
        await conn.close()


async def handle_verify(redis: aioredis.Redis, run_id: str) -> None:
    """Run the generated Playwright project and record pass/fail."""
    conn = await db.connect()
    proj = os.path.join(ARTIFACTS_ROOT, run_id, "playwright")

    async def publish(event: dict) -> None:
        await redis.publish(_channel(run_id), json.dumps(event))

    try:
        if not os.path.isdir(proj):
            await db.set_verify(conn, run_id, "no_project", "No generated project.")
            await publish({"event": "verify", "status": "no_project"})
            return
        await publish({"event": "verify", "status": "running"})

        async def sh(*cmd):
            pr = await asyncio.create_subprocess_exec(
                *cmd, cwd=proj, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT)
            try:
                o, _ = await asyncio.wait_for(pr.communicate(), timeout=300)
            except asyncio.TimeoutError:
                pr.kill(); return 1, "timed out"
            return pr.returncode, o.decode(errors="replace")

        rc, log = await sh("npm", "install", "--no-audit", "--no-fund")
        if rc != 0:
            await db.set_verify(conn, run_id, "failed", ("npm install failed: " + log)[-2000:])
            await publish({"event": "verify", "status": "failed"})
            return
        await sh("npx", "--no-install", "playwright", "install", "chromium")
        rc, text = await sh("npx", "--no-install", "playwright", "test", "--reporter=line")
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


async def main() -> None:
    redis = aioredis.from_url(config.redis_url)
    print(f"[worker] up. provider={config.llm_provider} storage={get_storage().name}")
    while True:
        _, payload = await redis.blpop(RUN_QUEUE)
        msg = json.loads(payload)
        run_id, kind = msg["run_id"], msg.get("kind", "run")
        print(f"[worker] picked {kind} {run_id}")
        if kind == "verify":
            await handle_verify(redis, run_id)
        else:
            await handle(redis, run_id)


if __name__ == "__main__":
    asyncio.run(main())
