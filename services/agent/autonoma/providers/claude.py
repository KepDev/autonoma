"""Anthropic Claude provider (Messages API, via httpx — no SDK dependency)."""
from autonoma.config import config
from autonoma.providers.http import post_json


class ClaudeProvider:
    name = "claude"

    async def complete(self, system: str, user: str, json_mode: bool = False) -> str:
        if json_mode:
            system = system + " Respond with valid JSON only, no prose."
        payload = {
            "model": config.anthropic_model,
            "max_tokens": config.llm_max_tokens,
            "system": system,
            "messages": [{"role": "user", "content": user}],
        }
        headers = {
            "x-api-key": config.anthropic_api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }
        data = await post_json("https://api.anthropic.com/v1/messages", payload, headers)
        return "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
