"""Minimal DB access for the worker (raw asyncpg — keeps agent independent of api)."""
import uuid

import asyncpg

from agent.config import PG_DSN


async def connect() -> asyncpg.Connection:
    return await asyncpg.connect(PG_DSN)


async def get_run(conn: asyncpg.Connection, run_id: str) -> asyncpg.Record | None:
    return await conn.fetchrow("SELECT id, prompt, status FROM runs WHERE id = $1", run_id)


async def set_status(conn: asyncpg.Connection, run_id: str, status: str,
                     verdict: str | None = None) -> None:
    await conn.execute(
        "UPDATE runs SET status = $2, verdict = COALESCE($3, verdict) WHERE id = $1",
        run_id, status, verdict,
    )


async def add_step(conn: asyncpg.Connection, run_id: str, idx: int, action: str,
                   detail: str, observation: str, status: str = "ok") -> None:
    await conn.execute(
        """INSERT INTO run_steps (id, run_id, idx, action, detail, observation, status)
           VALUES ($1, $2, $3, $4, $5, $6, $7)""",
        str(uuid.uuid4()), run_id, idx, action, detail, observation, status,
    )
