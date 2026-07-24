"""Runs API: create a natural-language task and enqueue it for the agent worker.

Runs are scoped to the authenticated user. Live step updates are streamed over
the WebSocket in app/api/ws.py (channel autonoma:run:<id>).
"""
import json

import redis.asyncio as aioredis
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.db import get_db
from app.core.deps import get_current_user
from app.models import Run, RunStep, User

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
async def create_run(body: CreateRun, db: AsyncSession = Depends(get_db),
                     user: User = Depends(get_current_user)) -> RunOut:
    run = Run(prompt=body.prompt, project_id=body.project_id, user_id=user.id, status="queued")
    db.add(run)
    await db.commit()
    await db.refresh(run)

    redis = aioredis.from_url(settings.redis_url)
    await redis.rpush(RUN_QUEUE, json.dumps({"run_id": run.id}))
    await redis.aclose()

    return RunOut(id=run.id, prompt=run.prompt, status=run.status, verdict=run.verdict)


@router.get("", response_model=list[RunOut])
async def list_runs(db: AsyncSession = Depends(get_db),
                    user: User = Depends(get_current_user)) -> list[RunOut]:
    stmt = select(Run).where(Run.user_id == user.id).order_by(Run.created_at.desc())
    rows = (await db.execute(stmt)).scalars().all()
    return [RunOut(id=r.id, prompt=r.prompt, status=r.status, verdict=r.verdict) for r in rows]


@router.get("/{run_id}")
async def get_run(run_id: str, db: AsyncSession = Depends(get_db),
                  user: User = Depends(get_current_user)) -> dict:
    run = await db.get(Run, run_id)
    if run is None or (run.user_id != user.id and user.role != "admin"):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Run not found")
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
