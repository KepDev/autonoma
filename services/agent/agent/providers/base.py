"""Provider abstraction: one interface for Claude / GPT / Gemini / Ollama."""
from typing import Protocol


class LLMProvider(Protocol):
    name: str

    async def complete(self, system: str, user: str) -> str:
        """Return the model's text completion for a system+user prompt."""
        ...
