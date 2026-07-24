import os


class Config:
    database_url = os.getenv("DATABASE_URL", "postgresql://autonoma:autonoma@localhost:5432/autonoma")
    redis_url = os.getenv("REDIS_URL", "redis://localhost:6379/0")
    llm_provider = os.getenv("LLM_PROVIDER", "ollama")
    ollama_base_url = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
    ollama_model = os.getenv("OLLAMA_MODEL", "qwen3:1.7b")
    anthropic_api_key = os.getenv("ANTHROPIC_API_KEY", "")
    anthropic_model = os.getenv("ANTHROPIC_MODEL", "claude-sonnet-5")


config = Config()

# asyncpg wants a plain postgres URL (no +asyncpg driver suffix).
PG_DSN = config.database_url.replace("+asyncpg", "")
