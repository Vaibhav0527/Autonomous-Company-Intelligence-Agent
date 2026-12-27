"""Tests for centralized configuration loading and secret safety."""

import pytest
from pydantic import ValidationError

from backend.app.core.config import Settings, clear_settings_cache, get_settings


def test_settings_load_without_api_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    """Missing API keys must not break application startup."""
    clear_settings_cache()
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)

    settings = Settings(_env_file=None)
    assert settings.APP_NAME == "LeadScope"
    assert settings.LLM_PROVIDER == "gemini"
    assert settings.has_gemini_key is False
    assert settings.has_groq_key is False
    assert settings.has_tavily_key is False
    assert settings.is_llm_configured() is False


def test_empty_string_api_keys_normalize_to_none() -> None:
    """Blank string env values should normalize to None."""
    settings = Settings(
        _env_file=None,
        GEMINI_API_KEY="   ",
        GROQ_API_KEY="",
        TAVILY_API_KEY="",
    )
    assert settings.GEMINI_API_KEY is None
    assert settings.GROQ_API_KEY is None
    assert settings.TAVILY_API_KEY is None


def test_redacted_summary_never_exposes_secrets() -> None:
    """redacted_summary must never include raw API keys."""
    secret_gemini = "AIzaSyTestSecretValue1234567890"
    secret_tavily = "tvly-TestSecretValue1234567890"
    settings = Settings(
        _env_file=None,
        GEMINI_API_KEY=secret_gemini,
        TAVILY_API_KEY=secret_tavily,
    )
    summary = settings.redacted_summary()
    serialized = str(summary)
    assert secret_gemini not in serialized
    assert secret_tavily not in serialized
    assert summary["llm_configured"] is True
    assert summary["tavily_configured"] is True


def test_invalid_numeric_bounds_raise_validation_error() -> None:
    """Out-of-range operational limits must fail validation."""
    with pytest.raises(ValidationError):
        Settings(_env_file=None, MAX_PAGES_PER_DOMAIN=0)

    with pytest.raises(ValidationError):
        Settings(_env_file=None, REQUEST_TIMEOUT=1)


def test_get_settings_cache_reset() -> None:
    """get_settings should return a cached instance until cleared."""
    clear_settings_cache()
    s1 = get_settings()
    s2 = get_settings()
    assert s1 is s2
    clear_settings_cache()
    s3 = get_settings()
    assert s3 is not s1
