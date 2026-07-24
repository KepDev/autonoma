"""Serve run evidence (screenshots + video) to the dashboard.

Media tags (<img>, <video>) cannot send an Authorization header, so these
endpoints authenticate via a `token` query param (like the WebSocket). Access
is ownership-scoped and paths are confined to the artifacts root.
"""
import os

from fastapi import APIRouter, HTTPException, Query, status
from fastapi.responses import FileResponse, RedirectResponse
from sqlalchemy import select

from app.core.config import settings
from app.core.db import SessionLocal
from app.core.security import decode_token
from app.models import Run, RunStep, User

router = APIRouter(prefix="/runs", tags=["artifacts"])


async def _run_for_token(run_id: str, token: str) -> Run:
    user_id = decode_token(token)
    if user_id is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid token")
    async with SessionLocal() as db:
        run = await db.get(Run, run_id)
        user = await db.get(User, user_id)
        if run is None or user is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
        if run.user_id == user.id:
            return run
        if user.role == "admin" and user.org_id and run.user_id:
            owner = await db.get(User, run.user_id)
            if owner is not None and owner.org_id == user.org_id:
                return run
    raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")


def _serve(ref: str | None):
    if not ref:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No artifact")
    if ref.startswith("s3://"):
        # Presign for S3/R2-backed storage (best effort; local is the default).
        try:
            from agent.storage import get_storage  # type: ignore
            return RedirectResponse(get_storage().url(ref))
        except Exception:
            raise HTTPException(status.HTTP_501_NOT_IMPLEMENTED, "S3 serving unavailable")
    root = os.path.abspath(settings.artifacts_dir)
    path = os.path.abspath(os.path.join(root, ref))
    if not path.startswith(root + os.sep):           # block path traversal
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Forbidden")
    if not os.path.exists(path):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "File missing")
    return FileResponse(path)


@router.get("/{run_id}/video")
async def run_video(run_id: str, token: str = Query("")):
    run = await _run_for_token(run_id, token)
    return _serve(run.video_path)


@router.get("/{run_id}/steps/{idx}/image")
async def step_image(run_id: str, idx: int, token: str = Query("")):
    await _run_for_token(run_id, token)
    async with SessionLocal() as db:
        step = (await db.execute(
            select(RunStep).where(RunStep.run_id == run_id, RunStep.idx == idx)
        )).scalars().first()
    return _serve(step.screenshot if step else None)
