"""Stored company intelligence detail endpoint."""

import json

from fastapi import APIRouter, Request

from backend.app.core.exceptions import LeadScopeError
from backend.app.database.repository import ResearchRepository
from backend.app.schemas.api import CompanyDetailResponse
from backend.app.schemas.common import PageCategory, SourceEvidence, StructuredError, TokenUsage
from backend.app.schemas.intelligence import CompanyIntelligence, LeadershipMember
from backend.app.schemas.job import ResearchResult

router = APIRouter(prefix="/companies", tags=["companies"])


@router.get("/{result_id}", response_model=CompanyDetailResponse)
def get_company_detail(result_id: int, request: Request) -> CompanyDetailResponse:
    """Return complete stored intelligence, evidence, trace, and usage for a company result."""
    repo: ResearchRepository = request.app.state.repository
    rec = repo.get_company_result(result_id)
    if rec is None:
        raise LeadScopeError(
            f"Company result '{result_id}' not found.",
            error_code="COMPANY_RESULT_NOT_FOUND",
            status_code=404,
        )

    hydrated = ResearchResult.model_validate_json(rec.result_json) if rec.result_json else None
    intel: CompanyIntelligence | None = hydrated.intelligence if hydrated else None

    emails = [e.email for e in rec.emails]
    if not emails and intel and intel.contact_info:
        emails = list(intel.contact_info.emails)

    leadership = [
        LeadershipMember(
            name=m.name,
            role=m.role,
            linkedin_url=m.linkedin_url,
            source_url=m.source_url,
        )
        for m in rec.leadership
    ]
    if not leadership and intel and intel.leadership:
        leadership = list(intel.leadership)

    linkedin_profiles = [str(m.linkedin_url) for m in leadership if m.linkedin_url]

    sources = [
        SourceEvidence(
            url=s.url,
            page_category=PageCategory(s.page_category),
            field_name=s.field_name,
            excerpt=s.excerpt,
            source_type=s.source_type,
        )
        for s in rec.sources
    ]
    if not sources and intel and intel.sources:
        sources = list(intel.sources)

    return CompanyDetailResponse(
        result_id=rec.id,
        job_id=rec.job_id,
        domain=rec.domain,
        status=rec.status,
        company_name=rec.company_name or (intel.company_name if intel else None),
        company_overview=rec.company_overview or (intel.company_overview if intel else None),
        target_audience_icp=(
            rec.target_audience_icp or (intel.target_audience_icp if intel else None)
        ),
        emails=emails,
        leadership=leadership,
        linkedin_profiles=linkedin_profiles,
        sources=sources,
        confidence_score=rec.confidence_score,
        confidence_breakdown=(
            json.loads(rec.confidence_breakdown_json)
            if rec.confidence_breakdown_json
            else None
        ),
        extraction_status=rec.extraction_status,
        pages_discovered=rec.pages_discovered,
        pages_crawled=rec.pages_crawled,
        pages_visited=rec.pages_visited,
        duration_ms=rec.duration_ms,
        token_usage=(
            TokenUsage.model_validate_json(rec.token_usage_json)
            if rec.token_usage_json
            else TokenUsage()
        ),
        execution_trace=json.loads(rec.execution_trace_json) if rec.execution_trace_json else [],
        warnings=json.loads(rec.warnings_json) if rec.warnings_json else [],
        intelligence=intel,
        error=StructuredError.model_validate_json(rec.error_json) if rec.error_json else None,
        created_at=rec.created_at,
        started_at=rec.started_at,
        updated_at=rec.updated_at,
        completed_at=rec.completed_at,
    )
