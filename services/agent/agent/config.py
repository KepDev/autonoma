import os


class Config:
    database_url = os.getenv("DATABASE_URL", "postgresql://autonoma:autonoma@localhost:5432/autonoma")
    redis_url = os.getenv("REDIS_URL", "redis://localhost:6379/0")
    llm_provider = os.getenv("LLM_PROVIDER", "auto")
    ollama_base_url = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
    ollama_model = os.getenv("OLLAMA_MODEL", "qwen3:1.7b")
    anthropic_api_key = os.getenv("ANTHROPIC_API_KEY", "")
    anthropic_model = os.getenv("ANTHROPIC_MODEL", "claude-sonnet-5")
    openai_api_key = os.getenv("OPENAI_API_KEY", "")
    openai_model = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
    openai_base_url = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1")
    gemini_api_key = os.getenv("GEMINI_API_KEY", "")
    gemini_model = os.getenv("GEMINI_MODEL", "gemini-2.0-flash")
    llm_max_tokens = int(os.getenv("LLM_MAX_TOKENS", "1024"))
    llm_retries = int(os.getenv("LLM_RETRIES", "3"))
    run_timeout_s = int(os.getenv("RUN_TIMEOUT_SECONDS", "600"))
    a11y_check = os.getenv("A11Y_CHECK", "true").lower() != "false"
    public_url = os.getenv("PUBLIC_URL", "").rstrip("/")
    webhook_url = os.getenv("WEBHOOK_URL", "")
    webhook_secret = os.getenv("WEBHOOK_SECRET", "")
    jira_base_url = os.getenv("JIRA_BASE_URL", "").rstrip("/")
    jira_email = os.getenv("JIRA_EMAIL", "")
    jira_api_token = os.getenv("JIRA_API_TOKEN", "")
    jira_project_key = os.getenv("JIRA_PROJECT_KEY", "")
    jira_min_severity = os.getenv("JIRA_MIN_SEVERITY", "high")
    jira_max_issues_per_run = int(os.getenv("JIRA_MAX_ISSUES_PER_RUN", "5"))
    github_token = os.getenv("GITHUB_TOKEN", "")
    github_repo = os.getenv("GITHUB_REPO", "")          # owner/name
    github_min_severity = os.getenv("GITHUB_MIN_SEVERITY", "high")
    github_max_issues_per_run = int(os.getenv("GITHUB_MAX_ISSUES_PER_RUN", "5"))
    max_llm_calls = int(os.getenv("MAX_LLM_CALLS_PER_RUN", "40"))
    allow_private_network = os.getenv("ALLOW_PRIVATE_NETWORK", "true").lower() != "false"
    allowed_domains = [d.strip().lower() for d in os.getenv("ALLOWED_DOMAINS", "").split(",") if d.strip()]


config = Config()

# asyncpg wants a plain postgres URL (no +asyncpg driver suffix).
PG_DSN = config.database_url.replace("+asyncpg", "")
