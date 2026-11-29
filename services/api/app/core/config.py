"""Central settings, loaded from environment (12-factor)."""
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+asyncpg://autonoma:autonoma@localhost:5432/autonoma"
    redis_url: str = "redis://localhost:6379/0"
    jwt_secret: str = "change-me-in-prod"
    jwt_expire_minutes: int = 1440

    # Comma-separated allowed CORS origins; "*" keeps the historical open behaviour.
    # "production" makes the API refuse to start with insecure defaults.
    app_env: str = "development"
    password_min_length: int = 8
    cors_origins: str = "*"
    # Max /auth/login + /auth/register attempts per IP per minute (0 disables).
    auth_rate_limit_per_min: int = 10
    # Trust the last X-Forwarded-For hop (set only behind a reverse proxy).
    trust_proxy_headers: bool = False

    # Evidence in S3/R2 (same variables as the agent). Empty = local disk only.
    s3_endpoint: str = ""
    s3_bucket: str = ""
    s3_access_key: str = ""
    s3_secret_key: str = ""
    s3_region: str = "us-east-1"

    llm_provider: str = "ollama"
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "qwen3:1.7b"
    artifacts_dir: str = "artifacts"

    # Set ALLOW_REGISTRATION=false in prod to close open sign-ups on
    # /auth/register (the service account already exists). Login stays open.
    allow_registration: bool = True


settings = Settings()
