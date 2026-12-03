import pytest
from pydantic import ValidationError

from app.core.config import Environment
from tests.conftest import make_settings


def test_origins_parsed_from_comma_separated_string():
    s = make_settings(allowed_origins="chrome-extension://abc, chrome-extension://def")
    assert s.allowed_origins == ["chrome-extension://abc", "chrome-extension://def"]


@pytest.mark.parametrize(
    "overrides",
    [
        {"allowed_origins": "*"},
        {"allowed_origins": "http://localhost:3000"},
        {"log_level": "DEBUG"},
        {"log_json": False},
    ],
)
def test_production_rejects_unsafe_settings(overrides: dict[str, object]):
    with pytest.raises(ValidationError):
        make_settings(environment=Environment.PRODUCTION, **overrides)


def test_production_accepts_safe_settings():
    s = make_settings(
        environment=Environment.PRODUCTION, allowed_origins="chrome-extension://abcdef"
    )
    assert s.environment is Environment.PRODUCTION


def test_requires_asyncpg_driver():
    with pytest.raises(ValidationError):
        make_settings(database_url="postgresql://u:p@localhost:5432/db")


def test_invalid_log_level_rejected():
    with pytest.raises(ValidationError):
        make_settings(log_level="LOUD")


def test_blank_env_values_mean_not_configured(monkeypatch: pytest.MonkeyPatch):
    from app.core.config import Settings

    for key in ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "GOOGLE_REDIRECT_URIS", "TOKEN_KEYS"):
        monkeypatch.setenv(f"RADAR_{key}", "")
    monkeypatch.setenv("RADAR_DATABASE_URL", "postgresql+asyncpg://u:p@localhost:5432/db")
    s = Settings(_env_file=None)  # type: ignore[call-arg]
    assert s.google_configured is False
    assert s.token_keys is None and s.google_redirect_uris == []


def test_redirect_uris_must_be_extension_urls():
    with pytest.raises(ValidationError, match="chromiumapp"):
        make_settings(google_redirect_uris="https://evil.test/callback")
