from agent.config import config
from agent.providers.base import LLMProvider
from agent.providers.claude import ClaudeProvider
from agent.providers.ollama import OllamaProvider


def get_provider() -> LLMProvider:
    """Return the configured LLM provider. Extend here for openai/gemini."""
    provider = config.llm_provider
    if provider == "ollama":
        return OllamaProvider()
    if provider == "claude":
        return ClaudeProvider()
    # TODO: OpenAIProvider / GeminiProvider
    raise ValueError(f"Unsupported LLM_PROVIDER: {provider}")
