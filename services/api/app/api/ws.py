"""Live run stream: relay per-step events published by the worker to the client.

The worker PUBLISHes JSON messages on Redis channel `autonoma:run:<id>`; this
WebSocket subscribes and forwards them. Auth is via a `token` query param
(browsers can't set Authorization headers on WebSocket connections).
"""
import redis.asyncio as aioredis
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from sqlalchemy import select

from app.core.config import settings
from app.core.db import SessionLocal
from app.core.security import decode_token
from app.models import Run, User

router = APIRouter()


def channel(run_id: str) -> str:
    return f"autonoma:run:{run_id}"


@router.websocket("/ws/runs/{run_id}")
async def ws_run(websocket: WebSocket, run_id: str, token: str = "") -> None:
    user_id = decode_token(token)
    if user_id is None:
        await websocket.close(code=4401)
        return
    # Ownership check (admin access is scoped to the same org, never global).
    async with SessionLocal() as db:
        run = await db.get(Run, run_id)
        user = await db.get(User, user_id)
        owner_ok = False
        if run is not None and user is not None:
            if run.user_id == user.id:
                owner_ok = True
            elif user.role == "admin" and user.org_id is not None and run.user_id:
                owner = await db.get(User, run.user_id)
                owner_ok = owner is not None and owner.org_id == user.org_id
        if not owner_ok:
            await websocket.close(code=4404)
            return

    await websocket.accept()
    redis = aioredis.from_url(settings.redis_url)
    pubsub = redis.pubsub()
    await pubsub.subscribe(channel(run_id))
    try:
        async for msg in pubsub.listen():
            if msg.get("type") == "message":
                data = msg["data"]
                await websocket.send_text(data.decode() if isinstance(data, bytes) else data)
    except WebSocketDisconnect:
        pass
    finally:
        await pubsub.unsubscribe(channel(run_id))
        await pubsub.aclose()
        await redis.aclose()
