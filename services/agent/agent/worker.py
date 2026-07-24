"""Worker: consume runs from Redis, drive the agent loop, persist results + evidence."""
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


async def handle(run_id: str) -> None:
    conn = await db.connect()
    try:
        run = await db.get_run(conn, run_id)
        if run is None:
            return
        await db.set_status(conn, run_id, "running")
        artifacts_dir = os.path.join(ARTIFACTS_ROOT, run_id)
        os.makedirs(artifacts_dir, exist_ok=True)
        loop = AgentLoop(get_provider())
        result = await loop.run(run["prompt"], artifacts_dir=artifacts_dir)
        for s in result.steps:
            await db.add_step(conn, run_id, s.idx, s.action, s.detail,
                              s.observation, s.status, s.screenshot)
        await db.set_video(conn, run_id, result.video)
        await db.set_status(conn, run_id, "passed" if result.passed else "failed", result.verdict)
        print(f"[worker] run {run_id} -> {'passed' if result.passed else 'failed'}: {result.verdict}")
    except Exception as exc:  # noqa: BLE001
        await db.set_status(conn, run_id, "error", f"{exc}")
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
        await handle(run_id)


if __name__ == "__main__":
    asyncio.run(main())
