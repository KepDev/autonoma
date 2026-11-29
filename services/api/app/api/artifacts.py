"""Serve run evidence (screenshots + video) to the dashboard.

Media tags (<img>, <video>) cannot send an Authorization header, so these
endpoints authenticate via a `token` query param (like the WebSocket). Access
is ownership-scoped and paths are confined to the artifacts root.
"""
import io
import os
import zipfile

from fastapi import APIRouter, HTTPException, Query, Request, status
from fastapi.responses import FileResponse, RedirectResponse, Response
from sqlalchemy import select

from app.core.config import settings
from app.core.db import SessionLocal
from app.core.security import decode_token
from app.models import Run, RunStep, User

router = APIRouter(prefix="/runs", tags=["artifacts"])


async def _run_for_token(run_id: str, token: str, request: Request | None = None) -> Run:
    # Media tags can't send headers, so `?token=` is accepted; API clients may
    # instead send the usual `Authorization: Bearer` header (keeps it out of URLs).
    if not token and request is not None:
        auth = request.headers.get("authorization", "")
        if auth.lower().startswith("bearer "):
            token = auth[7:].strip()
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
            from autonoma.storage import get_storage  # type: ignore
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
async def run_video(run_id: str, request: Request, token: str = Query("")):
    run = await _run_for_token(run_id, token, request)
    return _serve(run.video_path)


@router.get("/{run_id}/steps/{idx}/image")
async def step_image(run_id: str, idx: int, request: Request, token: str = Query("")):
    await _run_for_token(run_id, token, request)
    async with SessionLocal() as db:
        step = (await db.execute(
            select(RunStep).where(RunStep.run_id == run_id, RunStep.idx == idx)
        )).scalars().first()
    return _serve(step.screenshot if step else None)


def _pw_dir(run_id: str) -> str:
    return os.path.join(os.path.abspath(settings.artifacts_dir), run_id, "playwright")


@router.get("/{run_id}/automation")
async def automation(run_id: str, request: Request, token: str = Query("")):
    """Preview the generated Playwright project (files + contents)."""
    await _run_for_token(run_id, token, request)
    base = _pw_dir(run_id)
    files = []
    _skip = {"node_modules", "test-results", "playwright-report", ".cache"}
    if os.path.isdir(base):
        for root, dirs, names in os.walk(base):
            dirs[:] = [d for d in dirs if d not in _skip]  # don't descend into deps/output
            for fn in sorted(names):
                if fn in ("package-lock.json", "yarn.lock", ".gitignore"):
                    continue  # generated/noise files: keep them in the zip, not the preview
                fp = os.path.join(root, fn)
                rel = os.path.relpath(fp, base).replace(os.sep, "/")
                try:
                    with open(fp, encoding="utf-8") as fh:
                        content = fh.read()
                except (UnicodeDecodeError, OSError):
                    continue  # skip binaries / unreadable files
                files.append({"path": rel, "content": content})
    return {"files": files}


@router.get("/{run_id}/automation.zip")
async def automation_zip(run_id: str, request: Request, token: str = Query("")):
    """Download the generated Playwright project as a zip."""
    await _run_for_token(run_id, token, request)
    base = _pw_dir(run_id)
    if not os.path.isdir(base):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No automation generated")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        _skip = {"node_modules", "test-results", "playwright-report", ".cache"}
        for root, dirs, names in os.walk(base):
            dirs[:] = [d for d in dirs if d not in _skip]
            for fn in names:
                fp = os.path.join(root, fn)
                z.write(fp, os.path.relpath(fp, base))
    buf.seek(0)
    return Response(buf.read(), media_type="application/zip", headers={
        "Content-Disposition": f"attachment; filename=autonoma-{run_id[:8]}-playwright.zip"})
