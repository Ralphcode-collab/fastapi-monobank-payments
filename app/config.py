from __future__ import annotations

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    monobank_token: str = Field(..., min_length=10)
    monobank_webhook_url: str = Field(..., pattern=r"^https?://")
    monobank_redirect_url: str = Field(..., pattern=r"^https?://")
    database_url: str = Field(..., pattern=r"^postgresql(\+psycopg2)?://")
    monobank_pubkey_ttl_sec: int = 3600
    log_level: str = "INFO"


settings = Settings()  # type: ignore[call-arg]
