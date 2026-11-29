"""Test fixtures: an ASGI client backed by SQLite with Redis stubbed out."""
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

_DB = os.path.join(tempfile.gettempdir(), "autonoma_pytest.db")
if os.path.exists(_DB):
    os.remove(_DB)
os.environ["DATABASE_URL"] = "sqlite+aiosqlite:///" + _DB.replace("\\", "/")
os.environ.setdefault("JWT_SECRET", "test-secret")
os.environ["AUTH_RATE_LIMIT_PER_MIN"] = "0"   # tests register many users from one IP
os.environ["PASSWORD_MIN_LENGTH"] = "1"       # legacy fixtures use short passwords

import pytest_asyncio  # noqa: E402
import app.api.runs as runs_mod  # noqa: E402


class _DummyRedis:
    async def rpush(self, *a):
        return 1

    async def aclose(self):
        pass


runs_mod.aioredis.from_url = lambda *a, **k: _DummyRedis()

from app.main import app  # noqa: E402
from app.core.db import init_models  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402


@pytest_asyncio.fixture
async def client():
    await init_models()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        yield c
