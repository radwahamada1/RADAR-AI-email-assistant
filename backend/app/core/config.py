"""Application settings, loaded from environment variables (prefix ``RADAR_``).

No secrets or environment-specific values are hard-coded. ``Settings`` validates combinations
that would be unsafe in production and refuses to start instead of silently degrading.
"""

from __future__ import annotations

import re
from enum import StrEnum
from functools import lru_cache
from typing import Annotated, Literal

from pydantic import Field, PostgresDsn, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Environment(StrEnum):
    DEVELOPMENT = "development"
    TEST = "test"
    PRODUCTION = "production"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="RADAR_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    environment: Environment = Environment.DEVELOPMENT
    database_url: PostgresDsn = Field(
        description="SQLAlchemy URL, e.g. postgresql+asyncpg://user:pass@host:5432/radar",
    )
    db_pool_size: int = Field(default=5, ge=1, le=50)
    db_statement_timeout_ms: int = Field(default=15_000, ge=100)

    log_level: str = "INFO"
    log_json: bool = True

    # Origins allowed to call the API with credentials. For the extension this is
    # "chrome-extension://<extension-id>". Comma-separated in the environment.
    allowed_origins: Annotated[list[str], NoDecode] = Field(default_factory=list)

    max_request_bytes: int = Field(default=64 * 1024, ge=1024)

    worker_poll_interval_s: float = Field(default=1.0, gt=0)
    worker_max_attempts: int = Field(default=5, ge=1, le=20)

    # --- Google OAuth (optional: without it the app runs, Google endpoints return 503) ---
    google_client_id: str | None = None
    google_client_secret: SecretStr | None = None
    # Exact redirect URIs the backend accepts, i.e. https://<extension-id>.chromiumapp.org/
    google_redirect_uris: Annotated[list[str], NoDecode] = Field(default_factory=list)
    # Overridable only so tests can point at a local fake; never change in production.
    google_auth_url: str = "https://accounts.google.com/o/oauth2/v2/auth"
    google_token_url: str = "https://oauth2.googleapis.com/token"  # noqa: S105 — URL, not a secret
    google_revoke_url: str = "https://oauth2.googleapis.com/revoke"
    gmail_api_base: str = "https://gmail.googleapis.com/gmail/v1"
    calendar_api_base: str = "https://www.googleapis.com/calendar/v3"

    # --- Token vault: key-encryption keys for stored refresh tokens -------------------
    # "v1:<base64 32 bytes>,v2:<base64 32 bytes>"; the active key encrypts, all keys decrypt.
    token_keys: SecretStr | None = None
    token_active_key: str | None = None

    # --- RADAR sessions -----------------------------------------------------------------
    access_token_ttl_s: int = Field(default=900, ge=60, le=3600)
    # Sliding: every refresh issues a new refresh token with a fresh lifetime, so the extension
    # stays signed in until the user logs out, as long as it is used at least once a year.
    refresh_token_ttl_s: int = Field(default=365 * 24 * 3600, ge=3600)
    oauth_state_ttl_s: int = Field(default=600, ge=60, le=1800)

    # --- Gmail sync ---------------------------------------------------------------------
    sync_window_days: int = Field(default=30, ge=1, le=365)
    sync_max_messages: int = Field(default=2000, ge=10, le=20_000)
    sync_page_size: int = Field(default=100, ge=1, le=500)
    sync_interval_s: int = Field(default=300, ge=60)
    gmail_max_concurrency: int = Field(default=5, ge=1, le=20)

    # --- AI. Without a key for the selected provider, AI features are disabled; the rest works.
    # "anthropic": Claude via the official SDK. "groq": any OpenAI-compatible chat-completions
    # endpoint (Groq by default; base URL configurable).
    llm_provider: Literal["anthropic", "groq"] = "anthropic"
    anthropic_api_key: SecretStr | None = None
    llm_model: str = "claude-opus-5-5"
    llm_effort: str = Field(default="medium", pattern="^(low|medium|high|xhigh|max)$")
    groq_api_key: SecretStr | None = None
    groq_model: str = "llama-3.3-70b-versatile"
    groq_base_url: str = "https://api.groq.com/openai/v1"
    ai_daily_email_limit: int = Field(default=300, ge=0, le=10_000)
    agent_max_steps: int = Field(default=8, ge=1, le=20)
    proposal_ttl_s: int = Field(default=900, ge=60, le=86_400)

    # --- Retention ------------------------------------------------------------------------
    retention_jobs_days: int = Field(default=14, ge=1)
    retention_sessions_days: int = Field(default=7, ge=1)
    retention_conversations_days: int = Field(default=30, ge=1)

    @property
    def ai_configured(self) -> bool:
        """True when the selected provider has a key (the other provider's key is ignored)."""
        if self.llm_provider == "groq":
            return self.groq_api_key is not None
        return self.anthropic_api_key is not None

    @property
    def active_llm_model(self) -> str:
        return self.groq_model if self.llm_provider == "groq" else self.llm_model

    @property
    def llm_key_setting(self) -> str:
        """Name of the environment variable the selected provider needs (for messages)."""
        return "RADAR_GROQ_API_KEY" if self.llm_provider == "groq" else "RADAR_ANTHROPIC_API_KEY"

    @property
    def google_configured(self) -> bool:
        return bool(
            self.google_client_id and self.google_client_secret and self.google_redirect_uris
        )

    @field_validator(
        "google_client_id",
        "google_client_secret",
        "token_keys",
        "token_active_key",
        "anthropic_api_key",
        "groq_api_key",
        mode="before",
    )
    @classmethod
    def _blank_is_unset(cls, value: object) -> object:
        # `KEY=` lines in .env files arrive as "": treat them as "not configured".
        return None if isinstance(value, str) and not value.strip() else value

    @field_validator("allowed_origins", "google_redirect_uris", mode="before")
    @classmethod
    def _split_csv(cls, value: object) -> object:
        if isinstance(value, str):
            return [o.strip() for o in value.split(",") if o.strip()]
        return value

    @field_validator("google_redirect_uris")
    @classmethod
    def _valid_redirects(cls, value: list[str]) -> list[str]:
        for uri in value:
            if not re.fullmatch(r"https://[a-p]{32}\.chromiumapp\.org/", uri):
                raise ValueError(
                    f"redirect URI {uri!r} must be an extension URL https://<id>.chromiumapp.org/"
                )
        return value

    @field_validator("log_level")
    @classmethod
    def _valid_log_level(cls, value: str) -> str:
        upper = value.upper()
        if upper not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
            raise ValueError(f"invalid log level: {value}")
        return upper

    @model_validator(mode="after")
    def _production_safety(self) -> Settings:
        if self.environment is Environment.PRODUCTION:
            if any(o == "*" or o.startswith("http://") for o in self.allowed_origins):
                raise ValueError("production forbids wildcard or plain-http CORS origins")
            if self.log_level == "DEBUG":
                raise ValueError("production forbids DEBUG logging (risk of leaking data)")
            if not self.log_json:
                raise ValueError("production requires JSON logs")
            google_hosts = (
                self.google_auth_url,
                self.google_token_url,
                self.google_revoke_url,
                self.gmail_api_base,
                self.calendar_api_base,
            )
            if any(not u.startswith("https://") for u in google_hosts):
                raise ValueError("production requires https Google endpoints")
            if self.llm_provider == "groq" and not self.groq_base_url.startswith("https://"):
                raise ValueError("production requires an https LLM endpoint (RADAR_GROQ_BASE_URL)")
        if self.google_configured and not self.token_keys:
            raise ValueError("RADAR_TOKEN_KEYS is required when Google sign-in is configured")
        if self.database_url.scheme != "postgresql+asyncpg":
            raise ValueError("database_url must use the postgresql+asyncpg driver")
        return self


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()  # values come from the environment
