"""Worker: consume runs from Redis, drive the agent loop, persist results + evidence.

Publishes live step events on Redis channel `autonoma:run:<id>` so the API can
relay them to the dashboard over WebSocket.
"""
import asyncio
import json
import os

import redis.asyncio as aioredis

from agent import db
from agent.config import config
from agent.loop import AgentLoop
from agent.providers import get_provider

RUN_QUEUE = "autonoma:runs"
ARTIFACTS_ROOT = os.getenv("ARTIFACTS_DIR", "artifacts")


def _channel(run_id: str) -> str:
    return f"autonoma:run:{run_id}"


async def handle(redis: aioredis.Redis, run_id: str) -> None:
    conn = await db.connect()

    async def publish(event: dict) -> None:
        await redis.publish(_channel(run_id), json.dumps(event))

    try:
        run = await db.get_run(conn, run_id)
        if run is None:
            return
        await db.set_status(conn, run_id, "running")
        await publish({"event": "status", "status": "running"})
        artifacts_dir = os.path.join(ARTIFACTS_ROOT, run_id)
        os.makedirs(artifacts_dir, exist_ok=True)
        loop = AgentLoop(get_provider())
        result = await loop.run(run["prompt"], artifacts_dir=artifacts_dir, on_step=publish)
        for s in result.steps:
            await db.add_step(conn, run_id, s.idx, s.action, s.detail,
                              s.observation, s.status, s.screenshot)
        await db.set_video(conn, run_id, result.video)
        final = "passed" if result.passed else "failed"
        await db.set_status(conn, run_id, final, result.verdict)
        await publish({"event": "status", "status": final, "verdict": result.verdict})
        print(f"[worker] run {run_id} -> {final}: {result.verdict}")
    except Exception as exc:  # noqa: BLE001
        await db.set_status(conn, run_id, "error", f"{exc}")
        await publish({"event": "status", "status": "error", "verdict": str(exc)})
        print(f"[worker] run {run_id} errored: {exc}")
    finally:
        await conn.close()


async def main() -> None:
    redis = aioredis.from_url(config.redis_url)
    print(f"[worker] up. provider={config.llm_provider} model={config.ollama_model}")
    while True:
        _, payload = await redis.blpop(RUN_QUEUE)
        run_id = json.loads(payload)["run_id"]
        print(f"[worker] picked run {run_id}")
        await handle(redis, run_id)


if __name__ == "__main__":
    asyncio.run(main())
