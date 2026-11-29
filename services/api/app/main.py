"""Autonoma API + dashboard entrypoint."""
import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from app.api import artifacts, auth, health, runs, ws
from app.core.config import settings
from app.core.db import init_models

STATIC_DIR = os.path.join(os.path.dirname(__file__), "static")
DEFAULT_JWT_SECRET = "change-me-in-prod"
logger = logging.getLogger("autonoma")


def cors_origins() -> list[str]:
    origins = [o.strip() for o in settings.cors_origins.split(",") if o.strip()]
    return ["*"] if (not origins or "*" in origins) else origins


@asynccontextmanager
async def lifespan(app: FastAPI):
    if settings.app_env == "production":
        problems = []
        if settings.jwt_secret == DEFAULT_JWT_SECRET or len(settings.jwt_secret) < 32:
            problems.append("JWT_SECRET must be a random string of at least 32 characters")
        if cors_origins() == ["*"]:
            problems.append("CORS_ORIGINS must list explicit origins (not '*')")
        if problems:
            raise RuntimeError("Refusing to start in production: " + "; ".join(problems))
    if settings.jwt_secret == DEFAULT_JWT_SECRET:
        logger.warning(
            "SECURITY: JWT_SECRET is the default value 'change-me-in-prod' - anyone can "
            "forge tokens. Set a long random JWT_SECRET before exposing this API.")
    if cors_origins() == ["*"]:
        logger.warning("CORS_ORIGINS is '*' (any origin allowed); restrict it in production.")
    await init_models()
    yield


app = FastAPI(title="Autonoma API", version="0.4.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins(),
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Total-Count"],
)

@app.middleware("http")
async def security_headers(request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    return response


app.include_router(health.router)
app.include_router(auth.router)
app.include_router(runs.router)
app.include_router(artifacts.router)
app.include_router(ws.router)


@app.get("/", include_in_schema=False)
async def dashboard():
    return FileResponse(os.path.join(STATIC_DIR, "dashboard.html"))
