"""Integration tests for auth, run scoping, approval and verification."""


async def _register(client, email):
    r = await client.post("/auth/register", json={"email": email, "password": "pw"})
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


async def test_health(client):
    r = await client.get("/health")
    assert r.status_code == 200 and r.json()["status"] == "ok"


async def test_dashboard_served(client):
    r = await client.get("/")
    assert r.status_code == 200 and "Autonoma" in r.text


async def test_runs_require_auth(client):
    assert (await client.get("/runs")).status_code == 401


async def test_register_login_me(client):
    tok = await _register(client, "me@test.com")
    H = {"Authorization": f"Bearer {tok}"}
    me = (await client.get("/auth/me", headers=H)).json()
    assert me["email"] == "me@test.com" and me["role"] == "admin"
    # wrong password rejected, good one accepted
    assert (await client.post("/auth/login", json={"email": "me@test.com", "password": "no"})).status_code == 401
    assert (await client.post("/auth/login", json={"email": "me@test.com", "password": "pw"})).status_code == 200


async def test_duplicate_email(client):
    await _register(client, "dup@test.com")
    r = await client.post("/auth/register", json={"email": "dup@test.com", "password": "pw"})
    assert r.status_code == 409


async def test_run_scoping(client):
    a = await _register(client, "owner@test.com")
    Ha = {"Authorization": f"Bearer {a}"}
    rid = (await client.post("/runs", headers=Ha, json={"prompt": "task"})).json()["id"]
    assert len((await client.get("/runs", headers=Ha)).json()) == 1
    # a different org's admin sees nothing and gets 404 on the run
    b = await _register(client, "other@test.com")
    Hb = {"Authorization": f"Bearer {b}"}
    assert (await client.get("/runs", headers=Hb)).json() == []
    assert (await client.get(f"/runs/{rid}", headers=Hb)).status_code == 404


async def test_get_run_shape_and_actions(client):
    tok = await _register(client, "shape@test.com")
    H = {"Authorization": f"Bearer {tok}"}
    rid = (await client.post("/runs", headers=H, json={"prompt": "task", "auto_approve": False})).json()["id"]
    g = (await client.get(f"/runs/{rid}", headers=H)).json()
    assert g["approved"] is False
    assert isinstance(g["findings"], list) and isinstance(g["steps"], list)
    assert "verify_status" in g and "video_path" in g
    assert (await client.post(f"/runs/{rid}/approve", headers=H)).status_code == 200
    assert (await client.post(f"/runs/{rid}/verify", headers=H)).status_code == 200
    # verify was queued -> status recorded
    assert (await client.get(f"/runs/{rid}", headers=H)).json()["verify_status"] == "running"


async def test_media_endpoint_bad_token(client):
    assert (await client.get("/runs/nope/video?token=bad")).status_code == 401


async def test_automation_accepts_bearer_header_and_scopes(client):
    ta = await _register(client, "autoh@test.com")
    Ha = {"Authorization": f"Bearer {ta}"}
    rid = (await client.post("/runs", headers=Ha, json={"prompt": "task"})).json()["id"]
    r = await client.get(f"/runs/{rid}/automation", headers=Ha)          # header instead of ?token=
    assert r.status_code == 200 and r.json() == {"files": []}
    r = await client.get(f"/runs/{rid}/automation?token={ta}")           # legacy query token still works
    assert r.status_code == 200
    assert (await client.get(f"/runs/{rid}/automation")).status_code == 401
    tb = await _register(client, "autoh2@test.com")
    assert (await client.get(f"/runs/{rid}/automation", headers={"Authorization": f"Bearer {tb}"})).status_code == 404
