"""Runs API: create a natural-language task, enqueue it, approve risky runs.

Runs are scoped to the authenticated user. Live step updates stream over the
WebSocket in app/api/ws.py. Risky steps are blocked unless the run is approved.
"""
import html
import json
import os
import shutil
from datetime import datetime, timedelta, timezone
from typing import Literal

import redis.asyncio as aioredis
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.db import get_db
from app.core.deps import get_current_user
from app.models import Finding, Run, RunStep, User

router = APIRouter(prefix="/runs", tags=["runs"])

RUN_QUEUE = "autonoma:runs"
FINISHED = ("passed", "failed", "error", "cancelled")
KNOWN_STATUSES = ("queued", "running") + FINISHED
CANCEL_VERDICT = "Cancelled by user"


async def _enqueue(run_id: str, kind: str = "run") -> None:
    redis = aioredis.from_url(settings.redis_url)
    await redis.rpush(RUN_QUEUE, json.dumps({"run_id": run_id, "kind": kind}))
    await redis.aclose()


def _utc(dt: datetime | None) -> datetime | None:
    """Timestamps are stored in UTC; SQLite hands them back naive."""
    if dt is not None and dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def _duration(run: Run) -> float | None:
    start, end = _utc(run.started_at), _utc(run.finished_at)
    if start is None or end is None:
        return None
    return round(max((end - start).total_seconds(), 0.0), 2)


class CreateRun(BaseModel):
    prompt: str
    project_id: str | None = None
    auto_approve: bool = False

    @field_validator("prompt")
    @classmethod
    def _prompt_len(cls, v: str) -> str:
        v = v.strip()
        if not 3 <= len(v) <= 4000:
            raise ValueError("prompt must be 3 to 4000 characters")
        return v


class RunOut(BaseModel):
    id: str
    prompt: str
    status: str
    verdict: str | None = None
    # Optional additions (null when not computed for this response).
    created_at: datetime | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    duration_s: float | None = None
    steps_count: int | None = None
    findings_count: int | None = None


def _out(run: Run, steps_count: int | None = None, findings_count: int | None = None) -> RunOut:
    return RunOut(id=run.id, prompt=run.prompt, status=run.status, verdict=run.verdict,
                  created_at=_utc(run.created_at), started_at=_utc(run.started_at),
                  finished_at=_utc(run.finished_at), duration_s=_duration(run),
                  steps_count=steps_count, findings_count=findings_count)


@router.post("", response_model=RunOut)
async def create_run(body: CreateRun, db: AsyncSession = Depends(get_db),
                     user: User = Depends(get_current_user)) -> RunOut:
    run = Run(prompt=body.prompt, project_id=body.project_id, user_id=user.id,
              approved=body.auto_approve, status="queued")
    db.add(run)
    await db.commit()
    await db.refresh(run)
    await _enqueue(run.id)
    return _out(run)


async def _owned_run(run_id: str, db: AsyncSession, user: User) -> Run:
    """Run owned by the user, or by a member of the user's own org when the user
    is an admin. Never across orgs (404 either way, to not leak existence)."""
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
    name: str = Field(min_length=1, max_length=300)
    base_url: str | None = None
    # Accept structured steps ({action,target,value}) AND free-text
    # sentences (plain strings). Free-text is parsed live by from_structured
    # -- this is how UnifyQA sends its human-written test-case steps.
    steps: list[dict | str] = Field(max_length=200)
    auto_approve: bool = False


@router.post("/testcases", response_model=RunOut, tags=["testcases"])
async def create_testcase(body: TestCaseIn, db: AsyncSession = Depends(get_db),
                          user: User = Depends(get_current_user)) -> RunOut:
    """Import a STRUCTURED test case (e.g. from UnifyQA) and run it — the steps
    are executed directly, with no natural-language parsing."""
    payload = {"name": body.name, "baseURL": body.base_url, "steps": body.steps}
    run = Run(prompt=body.name, spec_steps=json.dumps(payload), user_id=user.id,
              approved=body.auto_approve, status="queued")
    db.add(run)
    await db.commit()
    await db.refresh(run)
    await _enqueue(run.id)
    return _out(run)


def _list_filters(user: User, status_filter: str | None, q: str | None) -> list:
    conds = [Run.user_id == user.id]
    if status_filter:
        conds.append(Run.status == status_filter.strip().lower())
    if q and q.strip():
        needle = q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        conds.append(Run.prompt.ilike(f"%{needle}%", escape="\\"))
    return conds


@router.get("", response_model=list[RunOut])
async def list_runs(response: Response,
                    status_filter: str | None = Query(None, alias="status", max_length=32),
                    q: str | None = Query(None, max_length=200),
                    limit: int = Query(100, ge=1, le=500),
                    offset: int = Query(0, ge=0),
                    db: AsyncSession = Depends(get_db),
                    user: User = Depends(get_current_user)) -> list[RunOut]:
    conds = _list_filters(user, status_filter, q)
    total = (await db.execute(select(func.count()).select_from(Run).where(*conds))).scalar_one()
    rows = (await db.execute(
        select(Run).where(*conds).order_by(Run.created_at.desc(), Run.id)
        .limit(limit).offset(offset))).scalars().all()
    ids = [r.id for r in rows]
    steps_n: dict[str, int] = {}
    finds_n: dict[str, int] = {}
    if ids:
        steps_n = dict((await db.execute(
            select(RunStep.run_id, func.count()).where(RunStep.run_id.in_(ids))
            .group_by(RunStep.run_id))).all())
        finds_n = dict((await db.execute(
            select(Finding.run_id, func.count()).where(Finding.run_id.in_(ids))
            .group_by(Finding.run_id))).all())
    response.headers["X-Total-Count"] = str(total)
    return [_out(r, steps_n.get(r.id, 0), finds_n.get(r.id, 0)) for r in rows]


@router.get("/stats")
async def runs_stats(db: AsyncSession = Depends(get_db),
                     user: User = Depends(get_current_user)) -> dict:
    """Aggregates over the caller's own runs. Declared before /{run_id}."""
    mine = Run.user_id == user.id
    counts = dict((await db.execute(
        select(Run.status, func.count()).where(mine).group_by(Run.status))).all())
    by_status = {s: int(counts.get(s, 0)) for s in KNOWN_STATUSES}
    for s, n in counts.items():
        by_status.setdefault(s, int(n))
    total = sum(by_status.values())
    judged = by_status["passed"] + by_status["failed"] + by_status["error"]
    since = datetime.now(timezone.utc) - timedelta(days=7)
    last_7 = (await db.execute(
        select(func.count()).select_from(Run).where(mine, Run.created_at >= since))).scalar_one()
    spans = (await db.execute(
        select(Run.started_at, Run.finished_at)
        .where(mine, Run.started_at.is_not(None), Run.finished_at.is_not(None))
        .order_by(Run.created_at.desc()).limit(1000))).all()
    durs = [max((_utc(f) - _utc(s)).total_seconds(), 0.0) for s, f in spans]
    return {
        "total": total,
        "by_status": by_status,
        "finished": judged,
        "pass_rate": round(100.0 * by_status["passed"] / judged, 1) if judged else None,
        "avg_duration_s": round(sum(durs) / len(durs), 2) if durs else None,
        "last_7_days": int(last_7),
    }


@router.post("/{run_id}/approve", response_model=RunOut)
async def approve_run(run_id: str, db: AsyncSession = Depends(get_db),
                      user: User = Depends(get_current_user)) -> RunOut:
    """Approve a run's risky actions and re-run it end-to-end."""
    run = await _owned_run(run_id, db, user)
    run.approved = True
    run.status = "queued"
    run.cancel_requested = False
    await db.commit()
    await _enqueue(run.id)
    return _out(run)


@router.post("/{run_id}/verify", response_model=RunOut)
async def verify_run(run_id: str, db: AsyncSession = Depends(get_db),
                     user: User = Depends(get_current_user)) -> RunOut:
    """Execute the generated Playwright test and record its result."""
    run = await _owned_run(run_id, db, user)
    run.verify_status = "running"
    run.verify_detail = None
    await db.commit()
    await _enqueue(run.id, kind="verify")
    return _out(run)


@router.post("/{run_id}/autofix", response_model=RunOut)
async def autofix_run(run_id: str, db: AsyncSession = Depends(get_db),
                      user: User = Depends(get_current_user)) -> RunOut:
    """Generate + auto-repair the test until a deterministic green test is produced."""
    run = await _owned_run(run_id, db, user)
    run.autofix_status = "running"
    run.autofix_detail = None
    run.autofix_attempts = 0
    if run.status in FINISHED:
        run.cancel_requested = False   # a stale cancel must not abort the new job
    await db.commit()
    await _enqueue(run.id, kind="autofix")
    return _out(run)


@router.post("/{run_id}/cancel", response_model=RunOut)
async def cancel_run(run_id: str, db: AsyncSession = Depends(get_db),
                     user: User = Depends(get_current_user)) -> RunOut:
    """Ask the worker to stop a run. A queued run is cancelled immediately; a
    running one stops gracefully between two steps (status becomes 'cancelled')."""
    run = await _owned_run(run_id, db, user)
    if run.status in FINISHED:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Run already {run.status}")
    run.cancel_requested = True
    if run.status == "queued":
        run.status = "cancelled"
        run.verdict = CANCEL_VERDICT
        run.finished_at = datetime.now(timezone.utc)
    await db.commit()
    return _out(run)


@router.post("/{run_id}/rerun", response_model=RunOut)
async def rerun_run(run_id: str, db: AsyncSession = Depends(get_db),
                    user: User = Depends(get_current_user)) -> RunOut:
    """Clone a run (prompt / structured steps / project) into a new queued run."""
    src = await _owned_run(run_id, db, user)
    run = Run(prompt=src.prompt, spec_steps=src.spec_steps, project_id=src.project_id,
              user_id=user.id, approved=src.approved, status="queued")
    db.add(run)
    await db.commit()
    await db.refresh(run)
    await _enqueue(run.id)
    return _out(run)


def _remove_artifacts(run_id: str) -> None:
    root = os.path.abspath(settings.artifacts_dir)
    path = os.path.abspath(os.path.join(root, run_id))
    if os.path.dirname(path) == root and os.path.isdir(path):   # never leave the artifacts root
        shutil.rmtree(path, ignore_errors=True)


@router.delete("/{run_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_run(run_id: str, db: AsyncSession = Depends(get_db),
                     user: User = Depends(get_current_user)) -> Response:
    run = await _owned_run(run_id, db, user)
    if run.status == "running":
        raise HTTPException(status.HTTP_409_CONFLICT, "Run is running; cancel it first")
    await db.execute(delete(RunStep).where(RunStep.run_id == run_id))
    await db.execute(delete(Finding).where(Finding.run_id == run_id))
    await db.execute(delete(Run).where(Run.id == run_id))
    await db.commit()
    try:
        _remove_artifacts(run_id)
    except OSError:
        pass   # best effort
    return Response(status_code=status.HTTP_204_NO_CONTENT)


async def _load_detail(run: Run, db: AsyncSession) -> dict:
    steps = (await db.execute(
        select(RunStep).where(RunStep.run_id == run.id).order_by(RunStep.idx))).scalars().all()
    findings = (await db.execute(
        select(Finding).where(Finding.run_id == run.id).order_by(Finding.step_idx))).scalars().all()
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
        "created_at": _utc(run.created_at),
        "started_at": _utc(run.started_at),
        "finished_at": _utc(run.finished_at),
        "duration_s": _duration(run),
        "cancel_requested": bool(run.cancel_requested),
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


@router.get("/{run_id}")
async def get_run(run_id: str, db: AsyncSession = Depends(get_db),
                  user: User = Depends(get_current_user)) -> dict:
    return await _load_detail(await _owned_run(run_id, db, user), db)


def _fmt_dt(dt: datetime | None) -> str:
    return _utc(dt).strftime("%Y-%m-%d %H:%M:%S UTC") if dt else "-"


def _fmt_dur(s: float | None) -> str:
    if s is None:
        return "-"
    return f"{s:.1f} s" if s < 60 else f"{int(s // 60)} min {int(s % 60):02d} s"


def _evidence_url(base: str, run_id: str, step: dict) -> str | None:
    return f"{base}runs/{run_id}/steps/{step['idx']}/image" if step.get("screenshot") else None


def _md_cell(text: object) -> str:
    s = str(text or "").replace("\\", "\\\\").replace("|", "\\|").replace("\r", " ").replace("\n", " ")
    return s.replace("<", "&lt;").replace(">", "&gt;")   # no raw HTML in rendered Markdown


def _report_md(d: dict, base: str) -> str:
    lines = [
        f"# Rapport Autonoma - {_md_cell(d['prompt'])[:120]}", "",
        f"- **Statut** : {d['status']}",
        f"- **Verdict** : {_md_cell(d['verdict'])}",
        f"- **Prompt** : {_md_cell(d['prompt'])}",
        f"- **Créé** : {_fmt_dt(d['created_at'])}",
        f"- **Durée** : {_fmt_dur(d['duration_s'])}",
        f"- **Identifiant** : `{d['id']}`", "",
        "## Étapes", "",
    ]
    if d["steps"]:
        lines += ["| # | Action | Détail | Statut | Observation | Preuve |", "|---|---|---|---|---|---|"]
        for s in d["steps"]:
            ev = _evidence_url(base, d["id"], s)
            lines.append(f"| {s['idx'] + 1} | {_md_cell(s['action'])} | {_md_cell(s['detail'])} | "
                         f"{_md_cell(s['status'])} | {_md_cell(s['observation'])[:200]} | "
                         f"{'<' + ev + '>' if ev else '-'} |")
    else:
        lines.append("_Aucune étape enregistrée._")
    lines += ["", "## Constats", ""]
    if d["findings"]:
        for f in d["findings"]:
            lines.append(f"- **[{_md_cell(f['severity'])}]** {_md_cell(f['type'])} "
                         f"(étape {f['step_idx'] + 1}) : {_md_cell(f['message'])}")
    else:
        lines.append("_Aucun constat._")
    if d["video_path"]:
        lines += ["", f"Vidéo : <{base}runs/{d['id']}/video>"]
    lines += ["", "_Les liens de preuves exigent une authentification (jeton)._", ""]
    return "\n".join(lines)


def _report_html(d: dict, base: str) -> str:
    e = lambda v: html.escape(str(v if v is not None else ""), quote=True)  # noqa: E731
    rows = []
    for s in d["steps"]:
        ev = _evidence_url(base, d["id"], s)
        link = f'<a href="{e(ev)}" rel="noopener noreferrer">capture</a>' if ev else "-"
        rows.append(f"<tr><td>{s['idx'] + 1}</td><td>{e(s['action'])}</td><td>{e(s['detail'])}</td>"
                    f"<td class=\"st-{e(s['status'])}\">{e(s['status'])}</td>"
                    f"<td>{e(str(s['observation'] or '')[:300])}</td><td>{link}</td></tr>")
    steps_html = ("<table><thead><tr><th>#</th><th>Action</th><th>Détail</th><th>Statut</th>"
                  "<th>Observation</th><th>Preuve</th></tr></thead><tbody>" + "".join(rows)
                  + "</tbody></table>") if rows else "<p><em>Aucune étape enregistrée.</em></p>"
    finds = "".join(
        f"<li><strong class=\"sev-{e(f['severity'])}\">[{e(f['severity'])}]</strong> {e(f['type'])} "
        f"(étape {f['step_idx'] + 1}) : {e(f['message'])}</li>" for f in d["findings"])
    finds_html = f"<ul>{finds}</ul>" if finds else "<p><em>Aucun constat.</em></p>"
    video = (f'<p><a href="{e(base)}runs/{e(d["id"])}/video" rel="noopener noreferrer">Vidéo de la session</a></p>'
             if d["video_path"] else "")
    return f"""<!doctype html>
<html lang="fr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Rapport Autonoma - {e(d['prompt'][:80])}</title>
<style>
body{{font:15px/1.5 system-ui,Segoe UI,sans-serif;color:#1b2430;max-width:960px;margin:2rem auto;padding:0 1rem}}
h1{{font-size:1.4rem}} h2{{font-size:1.1rem;margin-top:2rem}}
dl{{display:grid;grid-template-columns:max-content 1fr;gap:.25rem 1rem}} dt{{font-weight:600}} dd{{margin:0;overflow-wrap:anywhere}}
table{{border-collapse:collapse;width:100%}} th,td{{border:1px solid #d5dbe3;padding:.4rem .6rem;text-align:left;vertical-align:top;overflow-wrap:anywhere}}
th{{background:#f1f4f8}} .st-ok,.st-passed{{color:#146c43}} .st-failed,.st-error{{color:#b02a37}} .sev-high{{color:#b02a37}}
</style></head><body>
<h1>Rapport Autonoma</h1>
<dl><dt>Statut</dt><dd>{e(d['status'])}</dd><dt>Verdict</dt><dd>{e(d['verdict'])}</dd>
<dt>Prompt</dt><dd>{e(d['prompt'])}</dd><dt>Créé</dt><dd>{e(_fmt_dt(d['created_at']))}</dd>
<dt>Durée</dt><dd>{e(_fmt_dur(d['duration_s']))}</dd><dt>Identifiant</dt><dd>{e(d['id'])}</dd></dl>
<h2>Étapes</h2>{steps_html}
<h2>Constats</h2>{finds_html}{video}
<p><small>Les liens de preuves exigent une authentification (jeton).</small></p>
</body></html>"""


@router.get("/{run_id}/report")
async def run_report(run_id: str, request: Request,
                     format: Literal["md", "json", "html"] = "html",
                     db: AsyncSession = Depends(get_db),
                     user: User = Depends(get_current_user)) -> Response:
    """Shareable report of one run (Markdown, JSON or self-contained HTML)."""
    d = await _load_detail(await _owned_run(run_id, db, user), db)
    base = str(request.base_url)
    if format == "json":
        d["steps"] = [{**s, "evidence_url": _evidence_url(base, run_id, s)} for s in d["steps"]]
        return Response(json.dumps(d, default=lambda o: o.isoformat(), ensure_ascii=False),
                        media_type="application/json")
    short = run_id[:8]
    if format == "md":
        return Response(_report_md(d, base), media_type="text/markdown; charset=utf-8", headers={
            "Content-Disposition": f'attachment; filename="autonoma-{short}.md"'})
    return Response(_report_html(d, base), media_type="text/html; charset=utf-8", headers={
        "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; img-src 'self'",
        "X-Content-Type-Options": "nosniff"})
