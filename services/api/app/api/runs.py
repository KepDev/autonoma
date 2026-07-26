"""Runs API: create a natural-language task, enqueue it, approve risky runs.

Runs are scoped to the authenticated user. Live step updates stream over the
WebSocket in app/api/ws.py. Risky steps are blocked unless the run is approved.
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
from app.models import Finding, Run, RunStep, User

router = APIRouter(prefix="/runs", tags=["runs"])

RUN_QUEUE = "autonoma:runs"


async def _enqueue(run_id: str, kind: str = "run") -> None:
    redis = aioredis.from_url(settings.redis_url)
    await redis.rpush(RUN_QUEUE, json.dumps({"run_id": run_id, "kind": kind}))
    await redis.aclose()


class CreateRun(BaseModel):
    prompt: str
    project_id: str | None = None
    auto_approve: bool = False


class RunOut(BaseModel):
    id: str
    prompt: str
    status: str
    verdict: str | None = None


@router.post("", response_model=RunOut)
async def create_run(body: CreateRun, db: AsyncSession = Depends(get_db),
                     user: User = Depends(get_current_user)) -> RunOut:
    run = Run(prompt=body.prompt, project_id=body.project_id, user_id=user.id,
              approved=body.auto_approve, status="queued")
    db.add(run)
    await db.commit()
    await db.refresh(run)
    await _enqueue(run.id)
    return RunOut(id=run.id, prompt=run.prompt, status=run.status, verdict=run.verdict)


async def _owned_run(run_id: str, db: AsyncSession, user: User) -> Run:
    run = await db.get(Run, run_id)
    if run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Run not found")
    if run.user_id == user.id:
        return run
    # An admin may see runs of users in their OWN org - never across orgs.
    if user.role == "admin" and run.user_id is not None:
        owner = await db.get(User, run.user_id)
        if owner is not None and owner.org_id == user.org_id and user.org_id is not None:
            return run
    raise HTTPException(status.HTTP_404_NOT_FOUND, "Run not found")


class TestCaseStep(BaseModel):
    action: str
    target: str | None = None
    value: str | None = None
    url: str | None = None


class TestCaseIn(BaseModel):
    name: str
    base_url: str | None = None
    # Accept structured steps ({action,target,value}) AND free-text
    # sentences (plain strings). Free-text is parsed live by from_structured
    # -- this is how UnifyQA sends its human-written test-case steps.
    steps: list[dict | str]
    auto_approve: bool = False


@router.post("/testcases", response_model=RunOut, tags=["testcases"])
async def create_testcase(body: TestCaseIn, db: AsyncSession = Depends(get_db),
                          user: User = Depends(get_current_user)) -> RunOut:
    """Import a STRUCTURED test case (e.g. from UnifyQA) and run it — the steps
    are executed directly, with no natural-language parsing."""
    import json as _json
    payload = {"name": body.name, "baseURL": body.base_url, "steps": body.steps}
    run = Run(prompt=body.name, spec_steps=_json.dumps(payload), user_id=user.id,
              approved=body.auto_approve, status="queued")
    db.add(run)
    await db.commit()
    await db.refresh(run)
    await _enqueue(run.id)
    return RunOut(id=run.id, prompt=run.prompt, status=run.status, verdict=run.verdict)


@router.get("", response_model=list[RunOut])
async def list_runs(db: AsyncSession = Depends(get_db),
                    user: User = Depends(get_current_user)) -> list[RunOut]:
    stmt = select(Run).where(Run.user_id == user.id).order_by(Run.created_at.desc())
    rows = (await db.execute(stmt)).scalars().all()
    return [RunOut(id=r.id, prompt=r.prompt, status=r.status, verdict=r.verdict) for r in rows]


@router.post("/{run_id}/approve", response_model=RunOut)
async def approve_run(run_id: str, db: AsyncSession = Depends(get_db),
                      user: User = Depends(get_current_user)) -> RunOut:
    """Approve a run's risky actions and re-run it end-to-end."""
    run = await _owned_run(run_id, db, user)
    run.approved = True
    run.status = "queued"
    await db.commit()
    await _enqueue(run.id)
    return RunOut(id=run.id, prompt=run.prompt, status=run.status, verdict=run.verdict)


CANCEL_KEY = "autonoma:cancel:{}"
_TERMINAL = {"passed", "failed", "error", "cancelled"}


@router.post("/{run_id}/cancel", response_model=RunOut)
async def cancel_run(run_id: str, db: AsyncSession = Depends(get_db),
                     user: User = Depends(get_current_user)) -> RunOut:
    """Request cancellation of a queued or running run.

    Sets a short-lived Redis flag the worker/agent loop checks between steps
    and aborts cooperatively. A run not started yet is cancelled at once."""
    run = await _owned_run(run_id, db, user)
    if run.status in _TERMINAL:
        return RunOut(id=run.id, prompt=run.prompt, status=run.status, verdict=run.verdict)
    redis = aioredis.from_url(settings.redis_url)
    await redis.set(CANCEL_KEY.format(run_id), "1", ex=600)
    await redis.aclose()
    if run.status == "queued":
        run.status = "cancelled"
        run.verdict = "Cancelled by user"
        await db.commit()
    return RunOut(id=run.id, prompt=run.prompt, status=run.status, verdict=run.verdict)


@router.post("/{run_id}/verify", response_model=RunOut)
async def verify_run(run_id: str, db: AsyncSession = Depends(get_db),
                     user: User = Depends(get_current_user)) -> RunOut:
    """Execute the generated Playwright test and record its result."""
    run = await _owned_run(run_id, db, user)
    run.verify_status = "running"
    run.verify_detail = None
    await db.commit()
    await _enqueue(run.id, kind="verify")
    return RunOut(id=run.id, prompt=run.prompt, status=run.status, verdict=run.verdict)


@router.post("/{run_id}/autofix", response_model=RunOut)
async def autofix_run(run_id: str, db: AsyncSession = Depends(get_db),
                      user: User = Depends(get_current_user)) -> RunOut:
    """Generate + auto-repair the test until a deterministic green test is produced."""
    run = await _owned_run(run_id, db, user)
    run.autofix_status = "running"
    run.autofix_detail = None
    run.autofix_attempts = 0
    await db.commit()
    await _enqueue(run.id, kind="autofix")
    return RunOut(id=run.id, prompt=run.prompt, status=run.status, verdict=run.verdict)


@router.get("/{run_id}")
async def get_run(run_id: str, db: AsyncSession = Depends(get_db),
                  user: User = Depends(get_current_user)) -> dict:
    run = await _owned_run(run_id, db, user)
    steps = (await db.execute(
        select(RunStep).where(RunStep.run_id == run_id).order_by(RunStep.idx))).scalars().all()
    findings = (await db.execute(
        select(Finding).where(Finding.run_id == run_id).order_by(Finding.step_idx))).scalars().all()
    return {
        "id": run.id,
        "prompt": run.prompt,
        "status": run.status,
        "verdict": run.verdict,
        "approved": run.approved,
        "verify_status": run.verify_status,
        "verify_detail": run.verify_detail,
        "autofix_status": run.autofix_status,
        "autofix_detail": run.autofix_detail,
        "autofix_attempts": run.autofix_attempts,
        "video_path": run.video_path,
        "steps": [
            {"idx": s.idx, "action": s.action, "detail": s.detail,
             "observation": s.observation, "screenshot": s.screenshot, "status": s.status}
            for s in steps
        ],
        "findings": [
            {"severity": f.severity, "type": f.type, "message": f.message,
             "step_idx": f.step_idx, "screenshot": f.screenshot}
            for f in findings
        ],
    }
