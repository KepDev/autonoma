"""OpenAI-compatible provider (OpenAI, or Azure/OpenRouter/vLLM via OPENAI_BASE_URL)."""
from autonoma.config import config
from autonoma.providers.http import post_json


class OpenAIProvider:
    name = "openai"

    async def complete(self, system: str, user: str, json_mode: bool = False) -> str:
        payload = {
            "model": config.openai_model,
            "temperature": 0.1 if json_mode else 0.6,
            "max_tokens": config.llm_max_tokens,
            "messages": [{"role": "system", "content": system},
                         {"role": "user", "content": user}],
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
            payload["messages"][0]["content"] += " Respond with valid JSON only."
        data = await post_json(
            f"{config.openai_base_url.rstrip('/')}/chat/completions", payload,
            headers={"Authorization": f"Bearer {config.openai_api_key}"})
        return data["choices"][0]["message"]["content"] or ""
