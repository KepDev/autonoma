"""Provider abstraction: one interface for Claude / GPT / Gemini / Ollama."""
from typing import Protocol


class LLMProvider(Protocol):
    name: str

    async def complete(self, system: str, user: str, json_mode: bool = False) -> str:
        """Return the model's text completion. When json_mode is True, request a
        strict JSON response (deterministic, no chain-of-thought)."""
        ...
