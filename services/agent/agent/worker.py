"""Worker: consume runs from Redis, drive the agent loop, upload evidence, persist.

Publishes live step events on Redis channel `autonoma:run:<id>` for the API's
WebSocket relay. Evidence is uploaded via the storage backend (local or S3/R2).
"""
import asyncio
import json
import os

import redis.asyncio as aioredis

from agent import db
from agent.config import config
from agent.loop import AgentLoop
from agent.providers import get_provider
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

    def upload(local_path: str | None, key: str) -> str | None:
        if not local_path or not os.path.exists(local_path):
            return local_path
        try:
            return storage.put_file(local_path, f"{run_id}/{key}")
        except Exception:
            return local_path  # fall back to the local path on upload failure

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
            shot_ref = upload(s.screenshot, f"shots/step_{s.idx:02d}.png")
            await db.add_step(conn, run_id, s.idx, s.action, s.detail,
                              s.observation, s.status, shot_ref)
        for f in result.findings:
            shot_ref = upload(f.screenshot, f"shots/step_{f.step_idx:02d}.png")
            await db.add_finding(conn, run_id, f.severity, f.type, f.message, f.step_idx, shot_ref)
        await db.set_video(conn, run_id, upload(result.video, "session.webm"))

        final = "passed" if result.passed else "failed"
        await db.set_status(conn, run_id, final, result.verdict)
        await publish({"event": "status", "status": final, "verdict": result.verdict,
                       "findings": len(result.findings)})
        print(f"[worker] run {run_id} -> {final} ({len(result.findings)} findings): {result.verdict}")
    except Exception as exc:  # noqa: BLE001
        await db.set_status(conn, run_id, "error", f"{exc}")
        await publish({"event": "status", "status": "error", "verdict": str(exc)})
        print(f"[worker] run {run_id} errored: {exc}")
    finally:
        await conn.close()


async def main() -> None:
    redis = aioredis.from_url(config.redis_url)
    print(f"[worker] up. provider={config.llm_provider} storage={get_storage().name}")
    while True:
        _, payload = await redis.blpop(RUN_QUEUE)
        run_id = json.loads(payload)["run_id"]
        print(f"[worker] picked run {run_id}")
        await handle(redis, run_id)


if __name__ == "__main__":
    asyncio.run(main())
