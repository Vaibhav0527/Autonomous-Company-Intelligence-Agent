"""FastAPI health check endpoint."""

from datetime import UTC, datetime

from fastapi import APIRouter, Request
from pydantic import BaseModel

from backend.app.core.config import get_settings
from backend.app.database.session import check_db_health

router = APIRouter(tags=["health"])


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
