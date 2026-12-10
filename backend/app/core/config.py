from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        env_ignore_empty=True,
    )

    app_name: str = "FinSight AI"
    app_env: str = "development"
    api_auth_token: SecretStr | None = None
    allowed_hosts: str = "localhost,127.0.0.1,127.0.0.1"
    api_host: str = "0.0.0.0"
    api_port: int = 8000
    database_url: str = "postgresql+asyncpg://finsight:finsight@localhost:5432/finsight"
    redis_url: str = "redis://localhost:6379/0"
    sec_user_agent: str | None = None
    alpha_vantage_api_key: SecretStr | None = None
    openai_api_key: SecretStr | None = None
    openai_model: str = "gpt-4.1-mini"
    public_api_base_url: str = "http://localhost:8000/api/v1"
    google_api_key: SecretStr | None = None
    langsmith_tracing: bool = False
    langsmith_api_key: SecretStr | None = None
    cors_origins: list[str] = ["http://localhost:5173"]


settings = Settings()
