"""Provider abstraction: one interface for Claude / GPT / Gemini / Ollama / none.

The LLM is OPTIONAL. Without one, Autonoma still runs deterministic goals
(URL + typed fields + explicit assertions) and structured test cases."""
from typing import Protocol


class LLMUnavailable(Exception):
    """No LLM is configured, or the configured one cannot be reached."""


class LLMProvider(Protocol):
    name: str

    async def complete(self, system: str, user: str, json_mode: bool = False) -> str:
        """Return the model's text completion. When json_mode is True, request a
        strict JSON response (deterministic, no chain-of-thought)."""
        ...


class NullProvider:
    """Explicit 'no LLM' mode: every call fails fast so callers use their
    deterministic fallbacks."""
    name = "none"

    async def complete(self, system: str, user: str, json_mode: bool = False) -> str:
        raise LLMUnavailable("no LLM configured (LLM_PROVIDER=none)")
