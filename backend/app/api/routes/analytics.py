"""Database-backed research analytics endpoint."""

from datetime import datetime

from fastapi import APIRouter, Query, Request

from backend.app.database.repository import ResearchRepository
from backend.app.schemas.api import AnalyticsResponse

router = APIRouter(prefix="/analytics", tags=["analytics"])


@router.get("", response_model=AnalyticsResponse)
def get_analytics(
    request: Request,
    date_from: datetime | None = Query(default=None),
    date_to: datetime | None = Query(default=None),
) -> AnalyticsResponse:
    """Calculate actual database-backed aggregate metrics with optional date filtering."""
    repo: ResearchRepository = request.app.state.repository
    data = repo.compute_analytics(date_from=date_from, date_to=date_to)
    return AnalyticsResponse(**data)
