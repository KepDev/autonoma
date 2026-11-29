"""Ollama provider (also fronts a Cloudflare-tunnelled local Ollama).

json_mode makes small models reliable for structured output: Ollama's
`format: json` grammar-constrains the response, a low temperature makes it
deterministic, and the qwen3 `/no_think` switch suppresses chain-of-thought.
"""
import httpx

from autonoma.config import config


class OllamaProvider:
    name = "ollama"

    async def complete(self, system: str, user: str, json_mode: bool = False) -> str:
        user_msg = user + (" /no_think" if json_mode else "")
        payload = {
            "model": config.ollama_model,
            "stream": False,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user_msg},
            ],
            "options": {"temperature": 0.1 if json_mode else 0.6},
        }
        if json_mode:
            payload["format"] = "json"
        async with httpx.AsyncClient(timeout=180) as client:
            r = await client.post(f"{config.ollama_base_url}/api/chat", json=payload)
            r.raise_for_status()
            return r.json()["message"]["content"]
