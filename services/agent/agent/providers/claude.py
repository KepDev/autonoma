"""Anthropic Claude provider (Messages API, via httpx — no SDK dependency)."""
import httpx

from agent.config import config


class ClaudeProvider:
    name = "claude"

    async def complete(self, system: str, user: str, json_mode: bool = False) -> str:
        if json_mode:
            system = system + " Respond with valid JSON only, no prose."
        payload = {
            "model": config.anthropic_model,
            "max_tokens": 1024,
            "system": system,
            "messages": [{"role": "user", "content": user}],
        }
        headers = {
            "x-api-key": config.anthropic_api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }
        async with httpx.AsyncClient(timeout=120) as client:
            r = await client.post("https://api.anthropic.com/v1/messages",
                                  json=payload, headers=headers)
            r.raise_for_status()
            blocks = r.json().get("content", [])
            return "".join(b.get("text", "") for b in blocks if b.get("type") == "text")
