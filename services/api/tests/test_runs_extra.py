"""Filters, stats, cancel, rerun, delete, report, validation, scoping, hardening."""
import json
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app.core.config import settings
from app.core.db import SessionLocal
from app.core.ratelimit import limiter
from app.models import Finding, Run, RunStep


async def _user(client, prefix="u"):
    email = f"{prefix}-{uuid.uuid4().hex[:8]}@test.com"
    r = await client.post("/auth/register", json={"email": email, "password": "pw"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


async def _mk(client, H, prompt="open the page"):
    r = await client.post("/runs", headers=H, json={"prompt": prompt})
    assert r.status_code == 200, r.text
    return r.json()["id"]


async def _patch(run_id, **fields):
    async with SessionLocal() as db:
        run = await db.get(Run, run_id)
        for k, v in fields.items():
            setattr(run, k, v)
        await db.commit()


async def test_list_filters_pagination_and_total(client):
    H = await _user(client)
    ids = [await _mk(client, H, p) for p in ("alpha login", "beta 100% sure", "gamma_x", "Alpha again")]
    await _patch(ids[0], status="passed")
    await _patch(ids[1], status="failed")

    r = await client.get("/runs", headers=H)
    assert r.status_code == 200 and r.headers["x-total-count"] == "4" and len(r.json()) == 4
    assert {"id", "prompt", "status", "verdict", "created_at", "duration_s",
            "steps_count", "findings_count"} <= set(r.json()[0])

    r = await client.get("/runs?status=passed", headers=H)
    assert [x["id"] for x in r.json()] == [ids[0]] and r.headers["x-total-count"] == "1"

    r = await client.get("/runs?q=ALPHA", headers=H)                  # case-insensitive
    assert len(r.json()) == 2
    # LIKE wildcards are literal
    assert len((await client.get("/runs?q=%25", headers=H)).json()) == 1      # '%'
    assert len((await client.get("/runs?q=_", headers=H)).json()) == 1       # '_' only in gamma_x
    assert len((await client.get("/runs?q=a_b", headers=H)).json()) == 0

    r = await client.get("/runs?limit=3&offset=0", headers=H)
    r2 = await client.get("/runs?limit=3&offset=3", headers=H)
    assert len(r.json()) == 3 and len(r2.json()) == 1 and r.headers["x-total-count"] == "4"
    assert not {x["id"] for x in r.json()} & {x["id"] for x in r2.json()}

    assert (await client.get("/runs?limit=501", headers=H)).status_code == 422
    assert (await client.get("/runs?limit=0", headers=H)).status_code == 422
    assert (await client.get("/runs?offset=-1", headers=H)).status_code == 422


async def test_counts_durations_and_stats(client):
    H = await _user(client)
    now = datetime.now(timezone.utc)
    a, b, c, d = [await _mk(client, H, f"stat run {i}") for i in range(4)]
    await _patch(a, status="passed", started_at=now - timedelta(seconds=10), finished_at=now - timedelta(seconds=4))
    await _patch(b, status="failed", started_at=now - timedelta(seconds=20), finished_at=now - timedelta(seconds=10))
    await _patch(c, status="error")
    await _patch(d, status="cancelled")
    async with SessionLocal() as db:
        db.add_all([RunStep(run_id=a, idx=0, action="navigate"), RunStep(run_id=a, idx=1, action="click"),
                    Finding(run_id=a, severity="high", type="x", message="m")])
        await db.commit()

    rows = {x["id"]: x for x in (await client.get("/runs", headers=H)).json()}
    assert rows[a]["steps_count"] == 2 and rows[a]["findings_count"] == 1
    assert rows[a]["duration_s"] == pytest.approx(6.0, abs=0.1)
    assert rows[c]["duration_s"] is None

    st = (await client.get("/runs/stats", headers=H)).json()
    assert st["total"] == 4 and st["last_7_days"] == 4
    assert st["by_status"]["passed"] == 1 and st["by_status"]["cancelled"] == 1
    assert st["finished"] == 3 and st["pass_rate"] == pytest.approx(33.3, abs=0.1)
    assert st["avg_duration_s"] == pytest.approx(8.0, abs=0.1)

    other = await _user(client)                       # stats are per user
    st2 = (await client.get("/runs/stats", headers=other)).json()
    assert st2["total"] == 0 and st2["pass_rate"] is None and st2["avg_duration_s"] is None
    assert (await client.get("/runs/stats")).status_code == 401


async def test_get_run_has_timestamps(client):
    H = await _user(client)
    rid = await _mk(client, H)
    g = (await client.get(f"/runs/{rid}", headers=H)).json()
    assert g["created_at"] and g["cancel_requested"] is False and g["duration_s"] is None
    assert g["created_at"].endswith("Z") or "+" in g["created_at"]


async def test_cancel_queued_running_finished(client):
    H = await _user(client)
    q = await _mk(client, H)
    r = await client.post(f"/runs/{q}/cancel", headers=H)
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    assert r.json()["verdict"] == "Cancelled by user" and r.json()["finished_at"]
    assert (await client.post(f"/runs/{q}/cancel", headers=H)).status_code == 409   # finished now

    run = await _mk(client, H)
    await _patch(run, status="running")
    r = await client.post(f"/runs/{run}/cancel", headers=H)
    assert r.status_code == 200 and r.json()["status"] == "running"
    assert (await client.get(f"/runs/{run}", headers=H)).json()["cancel_requested"] is True

    done = await _mk(client, H)
    await _patch(done, status="passed")
    assert (await client.post(f"/runs/{done}/cancel", headers=H)).status_code == 409

    # approving a cancelled run re-queues it and clears the cancel flag
    r = await client.post(f"/runs/{q}/approve", headers=H)
    assert r.json()["status"] == "queued"
    assert (await client.get(f"/runs/{q}", headers=H)).json()["cancel_requested"] is False


async def test_rerun_clones_run(client):
    H = await _user(client)
    tc = await client.post("/runs/testcases", headers=H, json={
        "name": "login case", "base_url": "https://x.test", "steps": ["open it", {"action": "click", "target": "#a"}]})
    rid = tc.json()["id"]
    r = await client.post(f"/runs/{rid}/rerun", headers=H)
    assert r.status_code == 200
    new = r.json()
    assert new["id"] != rid and new["status"] == "queued" and new["prompt"] == "login case"
    async with SessionLocal() as db:
        a, b = await db.get(Run, rid), await db.get(Run, new["id"])
        assert a.spec_steps == b.spec_steps and b.spec_steps
    other = await _user(client)
    assert (await client.post(f"/runs/{rid}/rerun", headers=other)).status_code == 404


async def test_delete_run(client):
    H = await _user(client)
    rid = await _mk(client, H)
    async with SessionLocal() as db:
        db.add_all([RunStep(run_id=rid, idx=0, action="read"),
                    Finding(run_id=rid, severity="warning", type="t", message="m")])
        await db.commit()
    await _patch(rid, status="running")
    assert (await client.delete(f"/runs/{rid}", headers=H)).status_code == 409
    await _patch(rid, status="failed")
    other = await _user(client)
    assert (await client.delete(f"/runs/{rid}", headers=other)).status_code == 404
    assert (await client.delete(f"/runs/{rid}", headers=H)).status_code == 204
    assert (await client.get(f"/runs/{rid}", headers=H)).status_code == 404
    async with SessionLocal() as db:
        from sqlalchemy import func, select
        assert (await db.execute(select(func.count()).select_from(RunStep).where(RunStep.run_id == rid))).scalar_one() == 0
        assert (await db.execute(select(func.count()).select_from(Finding).where(Finding.run_id == rid))).scalar_one() == 0
    assert (await client.delete(f"/runs/{rid}", headers=H)).status_code == 404


async def test_delete_removes_artifacts_dir(client, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "artifacts_dir", str(tmp_path))
    H = await _user(client)
    rid = await _mk(client, H)
    (tmp_path / rid / "shots").mkdir(parents=True)
    (tmp_path / rid / "shots" / "a.png").write_bytes(b"x")
    keep = tmp_path / "keep"
    keep.mkdir()
    await _patch(rid, status="passed")
    assert (await client.delete(f"/runs/{rid}", headers=H)).status_code == 204
    assert not (tmp_path / rid).exists() and keep.exists()


async def test_report_formats_and_escaping(client):
    H = await _user(client)
    rid = await _mk(client, H, "<script>alert(1)</script> check")
    await _patch(rid, status="failed", verdict="<img src=x onerror=alert(2)>")
    async with SessionLocal() as db:
        db.add_all([
            RunStep(run_id=rid, idx=0, action="click", detail="<b>x</b> | y", observation="<script>obs</script>",
                    screenshot="shots/step_00.png", status="failed"),
            Finding(run_id=rid, severity="high", type="step_error", message="<script>boom</script>", step_idx=0)])
        await db.commit()

    h = await client.get(f"/runs/{rid}/report?format=html", headers=H)
    assert h.status_code == 200 and h.headers["content-type"].startswith("text/html")
    assert "<script>" not in h.text and "&lt;script&gt;" in h.text and "onerror=" not in h.text.replace("&lt;img src=x onerror", "")
    assert f"/runs/{rid}/steps/0/image" in h.text and "default-src 'none'" in h.headers["content-security-policy"]
    assert (await client.get(f"/runs/{rid}/report", headers=H)).text == h.text      # html default

    md = await client.get(f"/runs/{rid}/report?format=md", headers=H)
    assert md.status_code == 200 and "<script>" not in md.text and "&lt;script&gt;" in md.text
    assert "| 1 | click |" in md.text and "high" in md.text and "attachment" in md.headers["content-disposition"]

    js = (await client.get(f"/runs/{rid}/report?format=json", headers=H)).json()
    assert js["id"] == rid and js["steps"][0]["evidence_url"].endswith(f"/runs/{rid}/steps/0/image")
    assert js["findings"][0]["severity"] == "high"

    assert (await client.get(f"/runs/{rid}/report?format=pdf", headers=H)).status_code == 422
    other = await _user(client)
    assert (await client.get(f"/runs/{rid}/report", headers=other)).status_code == 404
    assert (await client.get(f"/runs/{rid}/report")).status_code == 401


async def test_validation(client):
    H = await _user(client)
    assert (await client.post("/runs", headers=H, json={"prompt": "  ab  "})).status_code == 422
    assert (await client.post("/runs", headers=H, json={"prompt": "x" * 4001})).status_code == 422
    assert (await client.post("/runs", headers=H, json={"prompt": " " * 10})).status_code == 422
    r = await client.post("/runs", headers=H, json={"prompt": "  abc  "})
    assert r.status_code == 200 and r.json()["prompt"] == "abc"
    assert (await client.post("/runs", headers=H, json={"prompt": "x" * 4000})).status_code == 200

    ok = {"name": "n", "steps": ["a"]}
    assert (await client.post("/runs/testcases", headers=H, json=ok)).status_code == 200
    assert (await client.post("/runs/testcases", headers=H, json={**ok, "name": ""})).status_code == 422
    assert (await client.post("/runs/testcases", headers=H, json={**ok, "name": "n" * 301})).status_code == 422
    assert (await client.post("/runs/testcases", headers=H, json={**ok, "steps": ["s"] * 200})).status_code == 200
    assert (await client.post("/runs/testcases", headers=H, json={**ok, "steps": ["s"] * 201})).status_code == 422


async def test_same_org_admin_can_manage_member_run(client):
    from app.core.security import create_access_token
    from app.models import User
    H = await _user(client)
    me = (await client.get("/auth/me", headers=H)).json()
    async with SessionLocal() as db:
        member = User(email=f"m-{uuid.uuid4().hex[:6]}@t.com", hashed_password="x", role="member", org_id=me["org_id"])
        db.add(member)
        await db.commit()
        mid = member.id
    HM = {"Authorization": f"Bearer {create_access_token(mid)}"}
    rid = await _mk(client, HM)
    assert (await client.post(f"/runs/{rid}/cancel", headers=H)).status_code == 200       # admin, same org
    assert (await client.delete(f"/runs/{rid}", headers=H)).status_code == 204
    rid2 = await _mk(client, H)
    assert (await client.delete(f"/runs/{rid2}", headers=HM)).status_code == 404         # member != owner


async def test_cors_exposes_total_count(client):
    r = await client.options("/runs", headers={"Origin": "http://x.test",
                                                "Access-Control-Request-Method": "GET"})
    assert r.status_code == 200
    H = await _user(client)
    r = await client.get("/runs", headers={**H, "Origin": "http://x.test"})
    assert "x-total-count" in r.headers["access-control-expose-headers"].lower()


def test_cors_origins_parsing(monkeypatch):
    from app import main
    monkeypatch.setattr(settings, "cors_origins", "https://a.test, https://b.test")
    assert main.cors_origins() == ["https://a.test", "https://b.test"]
    monkeypatch.setattr(settings, "cors_origins", "*")
    assert main.cors_origins() == ["*"]
    monkeypatch.setattr(settings, "cors_origins", " ")
    assert main.cors_origins() == ["*"]


async def test_auth_rate_limit(client, monkeypatch):
    monkeypatch.setattr(settings, "auth_rate_limit_per_min", 3)
    limiter.reset()
    try:
        codes = [(await client.post("/auth/login", json={"email": "no@test.com", "password": "x"})).status_code
                 for _ in range(5)]
        assert codes[:3] == [401, 401, 401] and codes[3:] == [429, 429]
        r = await client.post("/auth/login", json={"email": "no@test.com", "password": "x"})
        assert r.headers["retry-after"].isdigit()
        # separate budget for /auth/register
        assert (await client.post("/auth/register", json={"email": "rl@test.com", "password": "pw"})).status_code == 200
    finally:
        limiter.reset()


async def test_startup_warns_on_default_secret(monkeypatch, caplog):
    from app import main
    monkeypatch.setattr(settings, "jwt_secret", main.DEFAULT_JWT_SECRET)
    with caplog.at_level("WARNING", logger="autonoma"):
        async with main.lifespan(main.app):
            pass
    assert any("JWT_SECRET" in rec.message for rec in caplog.records)
    caplog.clear()
    monkeypatch.setattr(settings, "jwt_secret", "a-strong-secret")
    with caplog.at_level("WARNING", logger="autonoma"):
        async with main.lifespan(main.app):
            pass
    assert not any("JWT_SECRET" in rec.message for rec in caplog.records)


async def test_schema_self_heal_adds_missing_columns(tmp_path):
    from sqlalchemy import inspect, text
    from sqlalchemy.ext.asyncio import create_async_engine
    from app.core.db import Base, _add_missing_columns
    from app import models  # noqa: F401

    eng = create_async_engine("sqlite+aiosqlite:///" + str(tmp_path / "old.db").replace("\\", "/"))
    async with eng.begin() as conn:
        await conn.execute(text(
            "CREATE TABLE runs (id VARCHAR PRIMARY KEY, project_id VARCHAR, user_id VARCHAR, "
            "prompt TEXT NOT NULL, status VARCHAR NOT NULL, verdict TEXT, video_path VARCHAR, "
            "approved BOOLEAN NOT NULL, model VARCHAR, created_at DATETIME DEFAULT CURRENT_TIMESTAMP)"))
        await conn.execute(text("INSERT INTO runs (id, prompt, status, approved) VALUES ('r1', 'p', 'passed', 1)"))
        await conn.run_sync(Base.metadata.create_all)
        added = await conn.run_sync(_add_missing_columns)
        assert {"runs.started_at", "runs.finished_at", "runs.cancel_requested", "runs.verify_status"} <= set(added)
        assert await conn.run_sync(_add_missing_columns) == []                 # idempotent
        cols = await conn.run_sync(lambda c: {x["name"] for x in inspect(c).get_columns("runs")})
        assert {"started_at", "finished_at", "cancel_requested", "spec_steps", "autofix_attempts"} <= cols
        row = (await conn.execute(text(
            "SELECT cancel_requested, verify_status, autofix_attempts, started_at FROM runs"))).one()
        assert tuple(row) == (0, "", 0, None)
    await eng.dispose()
