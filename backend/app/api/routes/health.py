"""FastAPI health check and configuration status endpoints."""

from datetime import UTC, datetime
from pathlib import Path

from fastapi import APIRouter, Request
from pydantic import BaseModel

from backend.app.core.config import get_settings
from backend.app.database.session import check_db_health
from backend.app.schemas.api import ConfigStatusResponse

router = APIRouter(tags=["health"])


def _check_browser_available() -> bool:
    """Check whether Playwright and a Chromium executable are available locally."""
    try:
        from playwright.sync_api import sync_playwright  # noqa: F401
    except Exception:
        return False
    cache_roots = [
        Path.home() / "AppData" / "Local" / "ms-playwright",
        Path.home() / ".cache" / "ms-playwright",
    ]
    return any(root.exists() and any(root.glob("chromium*")) for root in cache_roots)


class HealthResponse(BaseModel):
    """Health check response payload (strictly secret-free)."""

    status: str
    app_name: str
    version: str
    environment: str
    database: str
    llm_provider: str
    llm_configured: bool
    tavily_configured: bool
    timestamp: datetime


@router.get("/health", response_model=HealthResponse)
def health_check(request: Request) -> HealthResponse:
    """Return service, configuration, and SQLite connectivity status."""
    settings = get_settings()
    engine = getattr(request.app.state, "db_engine", None)
    db_ok = check_db_health(engine) if engine is not None else False

    return HealthResponse(
        status="ok" if db_ok else "degraded",
        app_name=settings.APP_NAME,
        version=settings.APP_VERSION,
        environment=settings.ENVIRONMENT,
        database="connected" if db_ok else "unavailable",
        llm_provider=settings.LLM_PROVIDER,
        llm_configured=settings.is_llm_configured(),
        tavily_configured=settings.has_tavily_key,
        timestamp=datetime.now(UTC),
    )


@router.get("/config/status", response_model=ConfigStatusResponse)
def config_status(request: Request) -> ConfigStatusResponse:
    """Return secret-free runtime configuration, limits, and dependency readiness."""
    settings = get_settings()
    engine = getattr(request.app.state, "db_engine", None)
    db_ok = check_db_health(engine) if engine is not None else False
    browser_ok = _check_browser_available()

    return ConfigStatusResponse(
        status="ok" if db_ok else "degraded",
        app_name=settings.APP_NAME,
        version=settings.APP_VERSION,
        environment=settings.ENVIRONMENT,
        database="connected" if db_ok else "unavailable",
        browser_available=browser_ok,
        llm_provider=settings.LLM_PROVIDER,
        llm_model=settings.LLM_MODEL,
        llm_configured=settings.is_llm_configured(),
        tavily_configured=settings.has_tavily_key,
        limits={
            "max_pages_per_domain": settings.MAX_PAGES_PER_DOMAIN,
            "max_crawl_depth": settings.MAX_CRAWL_DEPTH,
            "max_concurrent_domains": settings.MAX_CONCURRENT_DOMAINS,
            "max_concurrent_jobs": settings.MAX_CONCURRENT_JOBS,
            "max_domains_per_job": settings.MAX_DOMAINS_PER_JOB,
            "request_timeout": settings.REQUEST_TIMEOUT,
            "max_retries": settings.MAX_RETRIES,
            "max_input_tokens": settings.MAX_INPUT_TOKENS,
            "max_llm_requests_per_domain": settings.MAX_LLM_REQUESTS_PER_DOMAIN,
            "max_search_requests_per_domain": settings.MAX_SEARCH_REQUESTS_PER_DOMAIN,
            "max_agent_steps": settings.MAX_AGENT_STEPS,
            "respect_robots_txt": settings.RESPECT_ROBOTS_TXT,
        },
    )
