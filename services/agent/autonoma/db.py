"""Minimal DB access for the worker (raw asyncpg — keeps agent independent of api)."""
import uuid

import asyncpg

from autonoma.config import PG_DSN


async def connect() -> asyncpg.Connection:
    return await asyncpg.connect(PG_DSN)


async def get_run(conn: asyncpg.Connection, run_id: str) -> asyncpg.Record | None:
    return await conn.fetchrow(
        "SELECT id, prompt, status, approved, spec_steps, cancel_requested FROM runs WHERE id = $1",
        run_id)


async def is_cancel_requested(conn: asyncpg.Connection, run_id: str) -> bool:
    """Cheap poll used between agent steps. A deleted run counts as cancelled."""
    row = await conn.fetchrow("SELECT cancel_requested FROM runs WHERE id = $1", run_id)
    return row is None or bool(row["cancel_requested"])


async def clear_artifacts(conn: asyncpg.Connection, run_id: str) -> None:
    """Remove prior steps/findings so a re-run (e.g. after approval) is clean."""
    await conn.execute("DELETE FROM run_steps WHERE run_id = $1", run_id)
    await conn.execute("DELETE FROM findings WHERE run_id = $1", run_id)


TERMINAL_STATUSES = ("passed", "failed", "error", "cancelled")


async def set_status(conn: asyncpg.Connection, run_id: str, status: str,
                     verdict: str | None = None) -> None:
    """Update status/verdict and maintain the lifecycle timestamps: entering
    'running' stamps started_at (and clears finished_at), a terminal status stamps
    finished_at."""
    await conn.execute(
        "UPDATE runs SET status = $2::varchar, verdict = COALESCE($3, verdict), "
        "started_at = CASE WHEN $2::varchar = 'running' THEN now() ELSE started_at END, "
        "finished_at = CASE WHEN $2::varchar = 'running' THEN NULL "
        "WHEN $2::varchar = ANY($4::varchar[]) THEN now() ELSE finished_at END "
        "WHERE id = $1",
        run_id, status, verdict, list(TERMINAL_STATUSES),
    )


async def set_video(conn: asyncpg.Connection, run_id: str, video_ref: str | None) -> None:
    if video_ref:
        await conn.execute("UPDATE runs SET video_path = $2 WHERE id = $1", run_id, video_ref)


async def set_verify(conn: asyncpg.Connection, run_id: str, status: str,
                     detail: str | None = None) -> None:
    await conn.execute(
        "UPDATE runs SET verify_status = $2, verify_detail = $3 WHERE id = $1",
        run_id, status, detail)


async def set_autofix(conn: asyncpg.Connection, run_id: str, status: str,
                      detail: str | None = None, attempts: int | None = None) -> None:
    await conn.execute(
        "UPDATE runs SET autofix_status = $2, autofix_detail = COALESCE($3, autofix_detail), "
        "autofix_attempts = COALESCE($4, autofix_attempts) WHERE id = $1",
        run_id, status, detail, attempts)


async def add_step(conn: asyncpg.Connection, run_id: str, idx: int, action: str,
                   detail: str, observation: str, status: str = "ok",
                   screenshot: str | None = None) -> None:
    await conn.execute(
        """INSERT INTO run_steps (id, run_id, idx, action, detail, observation, screenshot, status)
           VALUES ($1, $2, $3, $4, $5, $6, $7, $8)""",
        str(uuid.uuid4()), run_id, idx, action, detail, observation, screenshot, status,
    )


async def add_finding(conn: asyncpg.Connection, run_id: str, severity: str, ftype: str,
                      message: str, step_idx: int, screenshot: str | None = None) -> None:
    await conn.execute(
        """INSERT INTO findings (id, run_id, severity, type, message, step_idx, screenshot)
           VALUES ($1, $2, $3, $4, $5, $6, $7)""",
        str(uuid.uuid4()), run_id, severity, ftype, message, step_idx, screenshot,
    )
