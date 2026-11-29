"""Tiny in-memory sliding-window rate limiter (per process, per client IP).

Meant as a brute-force brake on /auth/login and /auth/register. For a
multi-replica deployment, also rate-limit at the reverse proxy.
"""
import time
from collections import deque

from fastapi import HTTPException, Request, status

from app.core.config import settings

WINDOW_SECONDS = 60.0
_MAX_KEYS = 10_000


class SlidingWindowLimiter:
    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = {}

    def reset(self) -> None:
        self._hits.clear()

    def check(self, key: str, limit: int, window: float = WINDOW_SECONDS) -> float:
        """Record a hit. Returns 0 if allowed, else seconds until a slot frees up."""
        now = time.monotonic()
        q = self._hits.setdefault(key, deque())
        while q and now - q[0] >= window:
            q.popleft()
        if len(q) >= limit:
            return max(window - (now - q[0]), 0.1)
        q.append(now)
        if len(self._hits) > _MAX_KEYS:
            self._prune(now, window)
        return 0.0

    def _prune(self, now: float, window: float) -> None:
        for k in [k for k, q in self._hits.items() if not q or now - q[-1] >= window]:
            del self._hits[k]


limiter = SlidingWindowLimiter()


def client_ip(request: Request) -> str:
    if settings.trust_proxy_headers:
        fwd = request.headers.get("x-forwarded-for", "")
        if fwd:
            return fwd.split(",")[-1].strip()   # hop appended by our own proxy
    return request.client.host if request.client else "unknown"


async def auth_rate_limit(request: Request) -> None:
    """FastAPI dependency: 429 once an IP exceeds the per-minute auth budget."""
    limit = settings.auth_rate_limit_per_min
    if limit <= 0:
        return
    retry = limiter.check(f"{request.url.path}|{client_ip(request)}", limit)
    if retry:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS, "Too many attempts, retry later",
            headers={"Retry-After": str(int(retry) + 1)})
