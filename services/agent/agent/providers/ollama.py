"""Ollama provider (also fronts a Cloudflare-tunnelled local Ollama)."""
import httpx

from agent.config import config


class OllamaProvider:
    name = "ollama"

    async def complete(self, system: str, user: str) -> str:
        payload = {
            "model": config.ollama_model,
            "stream": False,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }
        async with httpx.AsyncClient(timeout=180) as client:
            r = await client.post(f"{config.ollama_base_url}/api/chat", json=payload)
            r.raise_for_status()
            return r.json()["message"]["content"]
