"""Central settings, loaded from environment (12-factor)."""
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+asyncpg://autonoma:autonoma@localhost:5432/autonoma"
    redis_url: str = "redis://localhost:6379/0"
    jwt_secret: str = "change-me-in-prod"
    jwt_expire_minutes: int = 1440

    llm_provider: str = "ollama"
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "qwen3:1.7b"
    artifacts_dir: str = "artifacts"

    # Set ALLOW_REGISTRATION=false in prod to close open sign-ups on
    # /auth/register (the service account already exists). Login stays open.
    allow_registration: bool = True


settings = Settings()
