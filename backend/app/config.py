from functools import lru_cache
from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    mode: str = "production"
    api_key: SecretStr = SecretStr("")
    database_url: str = "postgresql+asyncpg://logs:logs@postgres:5432/logs"
    redis_url: str = "redis://redis:6379/0"
    kafka_bootstrap: str = "kafka:9092"
    allowed_origin: str = "http://localhost:8080"
    ai_mode: str = "offline"
    embedding_model: str = "text-embedding-3-small"
    embedding_dimensions: int = 1536
    summary_model: str = "gpt-4o-mini"
    slack_webhook: SecretStr = SecretStr("")
    slack_enabled: bool = False
    anomaly_duration_seconds: int = Field(300, ge=60, le=3600)
    baseline_min_windows: int = Field(60, ge=5, le=1440)
    ingest_per_minute: int = Field(30000, ge=1)

    @model_validator(mode="after")
    def validate_security(self):
        if len(self.api_key.get_secret_value()) < 32:
            raise ValueError("API_KEY must contain at least 32 characters")
        if self.mode not in {"demo", "production"}:
            raise ValueError("MODE must be demo or production")
        if self.ai_mode not in {"offline", "live"}:
            raise ValueError("AI_MODE must be offline or live")
        if self.embedding_dimensions != 1536:
            raise ValueError("Database vector schema requires 1536 embedding dimensions")
        if self.slack_enabled:
            from urllib.parse import urlparse

            url = urlparse(self.slack_webhook.get_secret_value())
            if (
                url.scheme != "https"
                or url.hostname != "hooks.slack.com"
                or not url.path.startswith("/services/")
            ):
                raise ValueError("Slack webhook must use https://hooks.slack.com/services/...")
        return self


@lru_cache
def settings():
    return Settings()
