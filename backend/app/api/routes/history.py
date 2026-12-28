"""Paginated, filterable research job history endpoints."""

import json
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Query, Request

from backend.app.api.routes.research import _to_job_detail
from backend.app.core.exceptions import LeadScopeError
from backend.app.database.repository import ResearchRepository
from backend.app.schemas.api import HistoryListResponse, JobDetailResponse, JobSummary
from backend.app.schemas.common import StructuredError, TokenUsage

router = APIRouter(prefix="/history", tags=["history"])


@router.get("", response_model=HistoryListResponse)
def list_history(
    request: Request,
    page: int = Query(default=1, ge=1, le=1000),
    page_size: int = Query(default=20, ge=1, le=100),
    domain: str | None = Query(default=None, max_length=255),
    status: str | None = Query(default=None, max_length=32),
    date_from: datetime | None = Query(default=None),
    date_to: datetime | None = Query(default=None),
    sort_by: Literal["created_at", "updated_at", "status"] = Query(default="created_at"),
    sort_order: Literal["asc", "desc"] = Query(default="desc"),
) -> HistoryListResponse:
    """List persisted research jobs with pagination, search, status/date filters, and sorting."""
    repo: ResearchRepository = request.app.state.repository
    jobs, total = repo.list_jobs(
        page=page,
        page_size=page_size,
        domain=domain,
        status=status,
        date_from=date_from,
        date_to=date_to,
        sort_by=sort_by,
        sort_order=sort_order,
    )
    items = [
        JobSummary(
            job_id=j.id,
            status=j.status,
            domains=json.loads(j.domains_json),
            total_domains=j.total_domains,
            completed_domains=j.completed_domains,
            current_attempt=j.current_attempt,
            retry_count=j.retry_count,
            max_pages_per_domain=j.max_pages_per_domain,
            enable_external_search=j.enable_external_search,
            total_token_usage=(
                TokenUsage.model_validate_json(j.token_usage_json)
                if j.token_usage_json
                else TokenUsage(estimated_search_cost_usd=0.0)
            ),
            error=StructuredError.model_validate_json(j.error_json) if j.error_json else None,
            created_at=j.created_at,
            started_at=j.started_at,
            updated_at=j.updated_at,
            completed_at=j.completed_at,
        )
        for j in jobs
    ]
    return HistoryListResponse(items=items, total=total, page=page, page_size=page_size)


@router.get("/{job_id}", response_model=JobDetailResponse)
def get_history_detail(job_id: str, request: Request) -> JobDetailResponse:
    """Retrieve full persisted job record and results from history."""
    repo: ResearchRepository = request.app.state.repository
    job = repo.get_job(job_id)
    if job is None:
        raise LeadScopeError(
            f"Research job '{job_id}' not found.",
            error_code="JOB_NOT_FOUND",
            status_code=404,
        )
    records = repo.get_job_results(job_id)
    return _to_job_detail(job, records)
