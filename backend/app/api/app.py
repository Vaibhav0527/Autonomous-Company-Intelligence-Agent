"""FastAPI application initialization, lifespan management, security, and routing."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from backend.app.api.routes.analytics import router as analytics_router
from backend.app.api.routes.companies import router as companies_router
from backend.app.api.routes.health import router as health_router
from backend.app.api.routes.history import router as history_router
from backend.app.api.routes.research import router as research_router
from backend.app.core.config import get_settings
from backend.app.core.exceptions import LeadScopeError
from backend.app.core.logging import configure_logging, get_logger
from backend.app.database.repository import ResearchRepository
from backend.app.database.session import init_db
from backend.app.schemas.common import StructuredError
from backend.app.services.event_bus import EventBus
from backend.app.services.job_manager import ResearchJobManager

logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Initialize SQLite, recover interrupted jobs, wire JobManager, and clean up on exit."""
    settings = get_settings()
    configure_logging(settings.LOG_LEVEL)
    engine = init_db(settings.DATABASE_URL)
    repository = ResearchRepository(engine)
    recovered = repository.recover_interrupted_jobs()
    event_bus = EventBus(repository)
    job_manager = ResearchJobManager(
        repository=repository,
        event_bus=event_bus,
        settings=settings,
    )

    app.state.db_engine = engine
    app.state.repository = repository
    app.state.event_bus = event_bus
    app.state.job_manager = job_manager

    logger.info(
        "LeadScope backend initialized",
        extra={**settings.redacted_summary(), "recovered_interrupted_jobs": recovered},
    )
    yield
    await job_manager.shutdown()
    engine.dispose()
    logger.info("LeadScope backend shutdown complete")


def create_app() -> FastAPI:
    """Create and configure the FastAPI application."""
    settings = get_settings()
    app = FastAPI(
        title=settings.APP_NAME,
        version=settings.APP_VERSION,
        description="LeadScope — Autonomous Company Intelligence Agent API",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.CORS_ORIGINS,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def request_id_middleware(request: Request, call_next):
        req_id = request.headers.get("X-Request-ID") or str(uuid4())
        request.state.request_id = req_id
        response = await call_next(request)
        response.headers["X-Request-ID"] = req_id
        return response

    @app.exception_handler(LeadScopeError)
    async def leadscope_error_handler(request: Request, exc: LeadScopeError) -> JSONResponse:
        err = StructuredError(
            error_code=exc.error_code,
            message=exc.message,
            retryable=exc.retryable,
            details={**exc.details, "request_id": getattr(request.state, "request_id", None)},
        )
        return JSONResponse(status_code=exc.status_code, content=err.model_dump(mode="json"))

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        err = StructuredError(
            error_code="VALIDATION_ERROR",
            message="Invalid request parameters.",
            stage="validation",
            retryable=False,
            details={
                "errors": [
                    {"loc": list(e.get("loc", ())), "msg": e.get("msg", "")}
                    for e in exc.errors()
                ],
                "request_id": getattr(request.state, "request_id", None),
            },
        )
        return JSONResponse(status_code=422, content=err.model_dump(mode="json"))

    @app.exception_handler(Exception)
    async def unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
        req_id = getattr(request.state, "request_id", None)
        logger.exception("Unhandled API exception", extra={"request_id": req_id})
        err = StructuredError(
            error_code="INTERNAL_SERVER_ERROR",
            message="An unexpected internal error occurred.",
            retryable=False,
            details={"request_id": req_id},
        )
        return JSONResponse(status_code=500, content=err.model_dump(mode="json"))

    app.include_router(health_router, prefix="/api")
    app.include_router(research_router, prefix="/api")
    app.include_router(history_router, prefix="/api")
    app.include_router(companies_router, prefix="/api")
    app.include_router(analytics_router, prefix="/api")
    return app


app = create_app()
