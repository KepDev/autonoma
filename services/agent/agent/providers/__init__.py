from agent.config import config
from agent.providers.base import LLMProvider
from agent.providers.ollama import OllamaProvider


def get_provider() -> LLMProvider:
    """Return the configured LLM provider. Extend here for claude/openai/gemini."""
    if config.llm_provider == "ollama":
        return OllamaProvider()
    # TODO: ClaudeProvider / OpenAIProvider / GeminiProvider
    raise ValueError(f"Unsupported LLM_PROVIDER: {config.llm_provider}")
