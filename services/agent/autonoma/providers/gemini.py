"""Google Gemini provider (generateContent REST API)."""
from autonoma.config import config
from autonoma.providers.http import post_json


class GeminiProvider:
    name = "gemini"

    async def complete(self, system: str, user: str, json_mode: bool = False) -> str:
        gen_cfg = {"temperature": 0.1 if json_mode else 0.6,
                   "maxOutputTokens": config.llm_max_tokens}
        if json_mode:
            gen_cfg["responseMimeType"] = "application/json"
        payload = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": gen_cfg,
        }
        data = await post_json(
            f"https://generativelanguage.googleapis.com/v1beta/models/{config.gemini_model}:generateContent",
            payload, headers={"x-goog-api-key": config.gemini_api_key})
        parts = (data.get("candidates") or [{}])[0].get("content", {}).get("parts", [])
        return "".join(p.get("text", "") for p in parts)
