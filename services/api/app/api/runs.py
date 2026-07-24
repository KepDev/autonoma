"""Runs API: create a natural-language task and enqueue it for the agent worker.

MVP: persists the run and pushes its id onto a Redis list the worker consumes.
The full auth/RBAC and WebSocket live-stream come in later steps.
"""
import json

import redis.asyncio as aioredis
from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.db import get_db
from app.models import Run, RunStep

router = APIRouter(prefix="/runs", tags=["runs"])

RUN_QUEUE = "autonoma:runs"


class CreateRun(BaseModel):
    prompt: str
    project_id: str | None = None


class RunOut(BaseModel):
    id: str
    prompt: str
    status: str
    verdict: str | None = None


@router.post("", response_model=RunOut)
async def create_run(body: CreateRun, db: AsyncSession = Depends(get_db)) -> RunOut:
    run = Run(prompt=body.prompt, project_id=body.project_id, status="queued")
    db.add(run)
    await db.commit()
    await db.refresh(run)

    redis = aioredis.from_url(settings.redis_url)
    await redis.rpush(RUN_QUEUE, json.dumps({"run_id": run.id}))
    await redis.aclose()

    return RunOut(id=run.id, prompt=run.prompt, status=run.status, verdict=run.verdict)


@router.get("", response_model=list[RunOut])
async def list_runs(db: AsyncSession = Depends(get_db)) -> list[RunOut]:
    rows = (await db.execute(select(Run).order_by(Run.created_at.desc()))).scalars().all()
    return [RunOut(id=r.id, prompt=r.prompt, status=r.status, verdict=r.verdict) for r in rows]


@router.get("/{run_id}")
async def get_run(run_id: str, db: AsyncSession = Depends(get_db)) -> dict:
    run = await db.get(Run, run_id)
    if run is None:
        return {"error": "not_found"}
    steps = (
        await db.execute(select(RunStep).where(RunStep.run_id == run_id).order_by(RunStep.idx))
    ).scalars().all()
    return {
        "id": run.id,
        "prompt": run.prompt,
        "status": run.status,
        "verdict": run.verdict,
        "video_path": run.video_path,
        "steps": [
            {"idx": s.idx, "action": s.action, "detail": s.detail,
             "observation": s.observation, "screenshot": s.screenshot, "status": s.status}
            for s in steps
        ],
    }
