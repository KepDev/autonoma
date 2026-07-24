"""Autonoma API + dashboard entrypoint."""
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from app.api import artifacts, auth, health, runs, ws
from app.core.db import init_models

STATIC_DIR = os.path.join(os.path.dirname(__file__), "static")


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_models()
    yield


app = FastAPI(title="Autonoma API", version="0.3.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health.router)
app.include_router(auth.router)
app.include_router(runs.router)
app.include_router(artifacts.router)
app.include_router(ws.router)


@app.get("/", include_in_schema=False)
async def dashboard():
    return FileResponse(os.path.join(STATIC_DIR, "dashboard.html"))
