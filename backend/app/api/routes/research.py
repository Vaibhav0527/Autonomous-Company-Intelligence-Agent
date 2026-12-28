"""Research job lifecycle, SSE progress streaming, and export endpoints."""

import asyncio
import json
from collections.abc import AsyncIterator

from fastapi import APIRouter, Header, Query, Request, Response, status
from fastapi.responses import StreamingResponse

from backend.app.core.exceptions import LeadScopeError
from backend.app.database.models import CompanyResultRecord, ResearchJobRecord
from backend.app.database.repository import ResearchRepository
from backend.app.schemas.api import (
    JobDetailResponse,
    JobResultsItem,
    JobResultsResponse,
    ResearchAcceptedResponse,
    ResearchCreateRequest,
)
from backend.app.schemas.common import DomainStatus, JobStatus, StructuredError, TokenUsage
from backend.app.schemas.job import ResearchResult
from backend.app.services.event_bus import EventBus
from backend.app.services.export_service import (
    build_export_filename,
    export_job_csv,
    export_job_json,
)
from backend.app.services.job_manager import ResearchJobManager

router = APIRouter(prefix="/research", tags=["research"])

_TERMINAL_JOB_STATUSES = frozenset(
    {
        JobStatus.COMPLETED.value,
        JobStatus.FAILED.value,
        JobStatus.PARTIAL_FAILURE.value,
        JobStatus.CANCELLED.value,
        JobStatus.INTERRUPTED.value,
    }
)


def _hydrate_result(rec: CompanyResultRecord) -> ResearchResult:
    if rec.result_json:
        return ResearchResult.model_validate_json(rec.result_json)
    return ResearchResult(
        domain=rec.domain,
        status=DomainStatus(rec.status),
        pages_discovered=rec.pages_discovered,
        pages_crawled=rec.pages_crawled,
        pages_visited=rec.pages_visited,
        duration_ms=rec.duration_ms,
        token_usage=(
            TokenUsage.model_validate_json(rec.token_usage_json)
            if rec.token_usage_json
            else TokenUsage()
        ),
        error=(
            StructuredError.model_validate_json(rec.error_json) if rec.error_json else None
        ),
        started_at=rec.started_at,
        completed_at=rec.completed_at,
    )


def _to_job_detail(job: ResearchJobRecord, records: list[CompanyResultRecord]) -> JobDetailResponse:
    return JobDetailResponse(
        job_id=job.id,
        status=job.status,
        domains=json.loads(job.domains_json),
        total_domains=job.total_domains,
        completed_domains=job.completed_domains,
        current_attempt=job.current_attempt,
        retry_count=job.retry_count,
        max_pages_per_domain=job.max_pages_per_domain,
        enable_external_search=job.enable_external_search,
        total_token_usage=(
            TokenUsage.model_validate_json(job.token_usage_json)
            if job.token_usage_json
            else TokenUsage(estimated_search_cost_usd=0.0)
        ),
        error=StructuredError.model_validate_json(job.error_json) if job.error_json else None,
        created_at=job.created_at,
        started_at=job.started_at,
        updated_at=job.updated_at,
        completed_at=job.completed_at,
        results=[_hydrate_result(r) for r in records],
    )


def _get_repo(request: Request) -> ResearchRepository:
    return request.app.state.repository


def _get_manager(request: Request) -> ResearchJobManager:
    return request.app.state.job_manager


def _get_bus(request: Request) -> EventBus:
    return request.app.state.event_bus


@router.post("", response_model=ResearchAcceptedResponse, status_code=status.HTTP_202_ACCEPTED)
async def create_research_job(
    payload: ResearchCreateRequest,
    request: Request,
) -> ResearchAcceptedResponse:
    """Queue an asynchronous multi-domain research job and return immediately."""
    manager = _get_manager(request)
    job = manager.submit_job(
        raw_domains=payload.domains,
        max_pages_per_domain=payload.max_pages_per_domain,
        enable_external_search=payload.enable_external_search,
    )
    domains = json.loads(job.domains_json)
    return ResearchAcceptedResponse(
        job_id=job.id,
        status=JobStatus(job.status),
        total_domains=job.total_domains,
        domains=domains,
    )


@router.get("/{job_id}", response_model=JobDetailResponse)
def get_research_job(job_id: str, request: Request) -> JobDetailResponse:
    """Retrieve persisted job status, aggregate usage, and domain summaries."""
    repo = _get_repo(request)
    job = repo.get_job(job_id)
    if job is None:
        raise LeadScopeError(
            f"Research job '{job_id}' not found.",
            error_code="JOB_NOT_FOUND",
            status_code=404,
        )
    records = repo.get_job_results(job_id)
    return _to_job_detail(job, records)


@router.get("/{job_id}/results", response_model=JobResultsResponse)
def get_research_results(job_id: str, request: Request) -> JobResultsResponse:
    """Retrieve per-domain results with database IDs for company intelligence detail lookup."""
    repo = _get_repo(request)
    job = repo.get_job(job_id)
    if job is None:
        raise LeadScopeError(
            f"Research job '{job_id}' not found.",
            error_code="JOB_NOT_FOUND",
            status_code=404,
        )
    records = repo.get_job_results(job_id)
    return JobResultsResponse(
        job_id=job.id,
        status=job.status,
        total_domains=job.total_domains,
        completed_domains=job.completed_domains,
        total_token_usage=(
            TokenUsage.model_validate_json(job.token_usage_json)
            if job.token_usage_json
            else TokenUsage(estimated_search_cost_usd=0.0)
        ),
        results=[JobResultsItem(result_id=r.id, result=_hydrate_result(r)) for r in records],
    )


@router.post("/{job_id}/cancel", response_model=JobDetailResponse)
async def cancel_research_job(job_id: str, request: Request) -> JobDetailResponse:
    """Cancel a queued or running job while preserving already-completed domain results."""
    manager = _get_manager(request)
    repo = _get_repo(request)
    job = await manager.cancel_job(job_id)
    records = repo.get_job_results(job_id)
    return _to_job_detail(job, records)


@router.post(
    "/{job_id}/retry",
    response_model=JobDetailResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def retry_research_job(job_id: str, request: Request) -> JobDetailResponse:
    """Retry only failed domains of a finished job while preserving successful results."""
    manager = _get_manager(request)
    repo = _get_repo(request)
    job = manager.retry_failed_domains(job_id)
    records = repo.get_job_results(job_id)
    return _to_job_detail(job, records)


@router.get("/{job_id}/events")
async def stream_research_events(
    job_id: str,
    request: Request,
    last_event_id_header: str | None = Header(default=None, alias="Last-Event-ID"),
    last_event_id_query: int | None = Query(default=None, alias="last_event_id", ge=0),
    min_attempt: int | None = Query(default=None, ge=1),
) -> StreamingResponse:
    """Stream real-time Server-Sent Events with Last-Event-ID replay and heartbeats."""
    repo = _get_repo(request)
    bus = _get_bus(request)
    job = repo.get_job(job_id)
    if job is None:
        raise LeadScopeError(
            f"Research job '{job_id}' not found.",
            error_code="JOB_NOT_FOUND",
            status_code=404,
        )

    after_id = 0
    if last_event_id_header and last_event_id_header.isdigit():
        after_id = int(last_event_id_header)
    elif last_event_id_query is not None:
        after_id = last_event_id_query

    async def _event_generator() -> AsyncIterator[str]:
        queue = bus.subscribe(job_id)
        last_sent = after_id
        try:
            # Replay missed persisted events first.
            for ev in bus.replay_since(job_id, after_event_id=last_sent):
                ev_id = int(ev["event_id"])
                ev_attempt = int(ev.get("attempt_number", 1))
                if min_attempt is not None and ev_attempt < min_attempt:
                    if ev_id > last_sent:
                        last_sent = ev_id
                    continue
                if ev_id > last_sent:
                    last_sent = ev_id
                    yield f"id: {ev_id}\nevent: {ev['stage']}\ndata: {json.dumps(ev)}\n\n"

            current = repo.get_job(job_id)
            if current is not None and current.status in _TERMINAL_JOB_STATUSES:
                return

            while True:
                if await request.is_disconnected():
                    break
                try:
                    ev = await asyncio.wait_for(queue.get(), timeout=15.0)
                    ev_id = int(ev["event_id"])
                    ev_attempt = int(ev.get("attempt_number", 1))
                    if ev_id <= last_sent:
                        continue
                    if min_attempt is not None and ev_attempt < min_attempt:
                        last_sent = ev_id
                        continue
                    last_sent = ev_id
                    yield f"id: {ev_id}\nevent: {ev['stage']}\ndata: {json.dumps(ev)}\n\n"
                    if ev["stage"] in {"job_completed", "job_failed", "job_cancelled"}:
                        latest = repo.get_job(job_id)
                        if latest is not None and (
                            ev_attempt >= latest.current_attempt
                            and latest.status in _TERMINAL_JOB_STATUSES
                        ):
                            break
                except TimeoutError:
                    current = repo.get_job(job_id)
                    if current is not None and current.status in _TERMINAL_JOB_STATUSES:
                        # Drain any final persisted events before closing.
                        for tail_ev in bus.replay_since(job_id, after_event_id=last_sent):
                            tail_id = int(tail_ev["event_id"])
                            if tail_id > last_sent:
                                last_sent = tail_id
                                yield (
                                    f"id: {tail_id}\nevent: {tail_ev['stage']}\n"
                                    f"data: {json.dumps(tail_ev)}\n\n"
                                )
                        break
                    yield ": heartbeat\n\n"
        except asyncio.CancelledError:
            return
        finally:
            bus.unsubscribe(job_id, queue)

    return StreamingResponse(
        _event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/{job_id}/export/json")
def download_job_json(job_id: str, request: Request) -> Response:
    """Download complete structured JSON report for a research job."""
    repo = _get_repo(request)
    job = repo.get_job(job_id)
    if job is None:
        raise LeadScopeError(
            f"Research job '{job_id}' not found.",
            error_code="JOB_NOT_FOUND",
            status_code=404,
        )
    records = repo.get_job_results(job_id)
    content = export_job_json(job, records)
    filename = build_export_filename(job_id, "json")
    return Response(
        content=content,
        media_type="application/json; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/{job_id}/export/csv")
def download_job_csv(job_id: str, request: Request) -> Response:
    """Download formula-safe flattened CSV report for a research job."""
    repo = _get_repo(request)
    job = repo.get_job(job_id)
    if job is None:
        raise LeadScopeError(
            f"Research job '{job_id}' not found.",
            error_code="JOB_NOT_FOUND",
            status_code=404,
        )
    records = repo.get_job_results(job_id)
    content = export_job_csv(job, records)
    filename = build_export_filename(job_id, "csv")
    return Response(
        content=content,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
