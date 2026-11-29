import pytest

from app.core.config import settings
from app.main import app as _app
from app.main import lifespan


async def test_security_headers(client):
    r = await client.get("/health")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"


async def test_ready_reports_degraded_without_redis(client):
    r = await client.get("/health/ready")
    assert r.status_code == 503
    assert r.json()["checks"]["database"] == "ok"


async def test_short_password_rejected(client, monkeypatch):
    monkeypatch.setattr(settings, "password_min_length", 8)
    r = await client.post("/auth/register", json={"email": "s@test.com", "password": "short"})
    assert r.status_code == 422


async def test_production_refuses_insecure_config(monkeypatch):
    monkeypatch.setattr(settings, "app_env", "production")
    monkeypatch.setattr(settings, "jwt_secret", "change-me-in-prod")
    with pytest.raises(RuntimeError):
        async with lifespan(_app):
            pass
