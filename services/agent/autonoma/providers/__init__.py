from autonoma.config import config
from autonoma.providers.base import LLMProvider, NullProvider
from autonoma.providers.claude import ClaudeProvider
from autonoma.providers.ollama import OllamaProvider


def _ollama_reachable() -> bool:
    import httpx
    try:
        return httpx.get(f"{config.ollama_base_url}/api/tags", timeout=1.5).status_code == 200
    except Exception:  # noqa: BLE001
        return False


def get_provider() -> LLMProvider:
    """Return the configured LLM provider.

    none   - no LLM at all (deterministic mode)
    auto   - Ollama if reachable right now, otherwise none (default)
    ollama | claude | openai | gemini - explicit choice
    """
    provider = (config.llm_provider or "none").lower()
    if provider in ("none", "off", "disabled"):
        return NullProvider()
    if provider == "auto":
        return OllamaProvider() if _ollama_reachable() else NullProvider()
    if provider == "ollama":
        return OllamaProvider()
    if provider == "claude":
        return ClaudeProvider()
    if provider == "openai":
        from autonoma.providers.openai import OpenAIProvider
        return OpenAIProvider()
    if provider == "gemini":
        from autonoma.providers.gemini import GeminiProvider
        return GeminiProvider()
    raise ValueError(f"Unsupported LLM_PROVIDER: {provider}")
