"""Shared HTTP helper for LLM providers: bounded retries with exponential backoff
on transient failures (timeouts, 429, 5xx). Non-retryable 4xx fail fast."""
import asyncio

import httpx

from autonoma.config import config

_RETRY_STATUS = {408, 409, 425, 429, 500, 502, 503, 504, 529}


async def post_json(url: str, payload: dict, headers: dict | None = None,
                    timeout: float = 120, transport: httpx.AsyncBaseTransport | None = None,
                    base_delay: float = 1.0) -> dict:
    attempts = max(1, config.llm_retries)
    last: Exception | None = None
    for n in range(attempts):
        try:
            async with httpx.AsyncClient(timeout=timeout, transport=transport) as client:
                r = await client.post(url, json=payload, headers=headers)
            if r.status_code in _RETRY_STATUS and n < attempts - 1:
                await asyncio.sleep(base_delay * 2 ** n)
                continue
            r.raise_for_status()
            return r.json()
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            last = exc
            if n < attempts - 1:
                await asyncio.sleep(base_delay * 2 ** n)
    raise last if last else RuntimeError("LLM request failed")
