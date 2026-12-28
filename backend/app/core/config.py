"""Centralized environment configuration using pydantic-settings."""

from functools import lru_cache
from typing import Any, Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables and optional .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )

    APP_NAME: str = "LeadScope"
    APP_VERSION: str = "0.1.0"
    ENVIRONMENT: Literal["development", "staging", "production", "test"] = "development"

    # Server-side API keys (optional at startup; missing keys must not break Phase 1)
    GEMINI_API_KEY: SecretStr | None = None
    GROQ_API_KEY: SecretStr | None = None
    TAVILY_API_KEY: SecretStr | None = None

    # LLM settings
    LLM_PROVIDER: Literal["gemini", "groq"] = "gemini"
    LLM_MODEL: str = "gemini-3.5-flash-lite"

    # Database
    DATABASE_URL: str = "sqlite:///./outputs/leadscope.db"

    # Crawler & extraction limits
    MAX_PAGES_PER_DOMAIN: int = Field(default=10, ge=1, le=100)
    MAX_CRAWL_DEPTH: int = Field(default=2, ge=1, le=5)
    MAX_CONCURRENT_DOMAINS: int = Field(default=3, ge=1, le=20)
    MAX_CONCURRENT_JOBS: int = Field(default=2, ge=1, le=10)
    MAX_DOMAINS_PER_JOB: int = Field(default=20, ge=1, le=50)
    REQUEST_TIMEOUT: int = Field(default=30, ge=5, le=180)
    DOMAIN_RESEARCH_TIMEOUT: int = Field(default=120, ge=15, le=600)
    LLM_REQUEST_TIMEOUT: int = Field(default=30, ge=5, le=120)
    SEARCH_REQUEST_TIMEOUT: int = Field(default=15, ge=5, le=60)
    MAX_RETRIES: int = Field(default=3, ge=0, le=10)
    MAX_INPUT_TOKENS: int = Field(default=12000, ge=500, le=200000)
    MAX_LLM_REQUESTS_PER_DOMAIN: int = Field(default=3, ge=1, le=10)
    MAX_SEARCH_REQUESTS_PER_DOMAIN: int = Field(default=5, ge=0, le=20)
    MAX_AGENT_STEPS: int = Field(default=15, ge=7, le=50)
    RESPECT_ROBOTS_TXT: bool = True

    # Logging & CORS
    LOG_LEVEL: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    CORS_ORIGINS: list[str] = Field(
        default_factory=lambda: ["http://localhost:5173", "http://127.0.0.1:5173"]
    )

    @field_validator("GEMINI_API_KEY", "GROQ_API_KEY", "TAVILY_API_KEY", mode="before")
    @classmethod
    def _empty_secret_to_none(cls, value: Any) -> Any:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("LLM_MODEL")
    @classmethod
    def _validate_model_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("LLM_MODEL cannot be empty.")
        return cleaned

    @field_validator("DATABASE_URL")
    @classmethod
    def _validate_database_url(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("DATABASE_URL cannot be empty.")
        return cleaned

    @property
    def has_gemini_key(self) -> bool:
        """Return True if GEMINI_API_KEY is configured and non-empty."""
        return bool(self.GEMINI_API_KEY and self.GEMINI_API_KEY.get_secret_value().strip())

    @property
    def has_groq_key(self) -> bool:
        """Return True if GROQ_API_KEY is configured and non-empty."""
        return bool(self.GROQ_API_KEY and self.GROQ_API_KEY.get_secret_value().strip())

    @property
    def has_tavily_key(self) -> bool:
        """Return True if TAVILY_API_KEY is configured and non-empty."""
        return bool(self.TAVILY_API_KEY and self.TAVILY_API_KEY.get_secret_value().strip())

    def is_llm_configured(self) -> bool:
        """Check whether the active LLM_PROVIDER has a corresponding API key."""
        if self.LLM_PROVIDER == "gemini":
            return self.has_gemini_key
        if self.LLM_PROVIDER == "groq":
            return self.has_groq_key
        return False

    def redacted_summary(self) -> dict[str, Any]:
        """Return a safe, secret-free summary of active configuration."""
        return {
            "app_name": self.APP_NAME,
            "app_version": self.APP_VERSION,
            "environment": self.ENVIRONMENT,
            "llm_provider": self.LLM_PROVIDER,
            "llm_model": self.LLM_MODEL,
            "llm_configured": self.is_llm_configured(),
            "tavily_configured": self.has_tavily_key,
            "max_pages_per_domain": self.MAX_PAGES_PER_DOMAIN,
            "max_concurrent_domains": self.MAX_CONCURRENT_DOMAINS,
            "max_concurrent_jobs": self.MAX_CONCURRENT_JOBS,
            "max_domains_per_job": self.MAX_DOMAINS_PER_JOB,
            "request_timeout": self.REQUEST_TIMEOUT,
            "domain_research_timeout": self.DOMAIN_RESEARCH_TIMEOUT,
            "llm_request_timeout": self.LLM_REQUEST_TIMEOUT,
            "search_request_timeout": self.SEARCH_REQUEST_TIMEOUT,
            "max_retries": self.MAX_RETRIES,
            "max_input_tokens": self.MAX_INPUT_TOKENS,
            "max_agent_steps": self.MAX_AGENT_STEPS,
            "log_level": self.LOG_LEVEL,
        }


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached Settings instance."""
    return Settings()


def clear_settings_cache() -> None:
    """Clear cached Settings instance (useful for testing)."""
    get_settings.cache_clear()
