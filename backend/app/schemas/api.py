"""Pydantic request and response schemas for the Phase 6 REST API."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from backend.app.schemas.common import JobStatus, SourceEvidence, StructuredError, TokenUsage
from backend.app.schemas.intelligence import CompanyIntelligence, LeadershipMember
from backend.app.schemas.job import ResearchResult


class ResearchCreateRequest(BaseModel):
    """Request body for POST /api/research."""

    domains: list[str] = Field(..., min_length=1, max_length=50)
    max_pages_per_domain: int = Field(default=10, ge=1, le=50)
    enable_external_search: bool = Field(default=True)


class ResearchAcceptedResponse(BaseModel):
    """Immediate HTTP 202 response when an async research job is queued."""

    job_id: str
    status: JobStatus
    total_domains: int
    domains: list[str]


class ConfigStatusResponse(BaseModel):
    """Safe, secret-free runtime configuration and dependency status."""

    status: str
    app_name: str
    version: str
    environment: str
    database: str
    browser_available: bool
    llm_provider: str
    llm_model: str
    llm_configured: bool
    tavily_configured: bool
    limits: dict[str, int | bool]


class JobSummary(BaseModel):
    """Summary metadata for a research job."""

    job_id: str
    status: str
    domains: list[str]
    total_domains: int
    completed_domains: int
    current_attempt: int = 1
    retry_count: int = 0
    max_pages_per_domain: int
    enable_external_search: bool
    total_token_usage: TokenUsage
    error: StructuredError | None = None
    created_at: datetime
    started_at: datetime | None = None
    updated_at: datetime
    completed_at: datetime | None = None


class JobDetailResponse(JobSummary):
    """Full job record including per-domain summaries."""

    results: list[ResearchResult] = Field(default_factory=list)


class JobResultsItem(BaseModel):
    """Per-domain result item with database result_id for company detail links."""

    result_id: int
    result: ResearchResult


class JobResultsResponse(BaseModel):
    """Results payload for GET /api/research/{job_id}/results."""

    job_id: str
    status: str
    total_domains: int
    completed_domains: int
    total_token_usage: TokenUsage
    results: list[JobResultsItem] = Field(default_factory=list)


class HistoryListResponse(BaseModel):
    """Paginated job history response."""

    items: list[JobSummary]
    total: int
    page: int
    page_size: int


class CompanyDetailResponse(BaseModel):
    """Detailed stored company intelligence for GET /api/companies/{result_id}."""

    result_id: int
    job_id: str
    domain: str
    status: str
    company_name: str | None = None
    company_overview: str | None = None
    target_audience_icp: str | None = None
    emails: list[str] = Field(default_factory=list)
    leadership: list[LeadershipMember] = Field(default_factory=list)
    linkedin_profiles: list[str] = Field(default_factory=list)
    sources: list[SourceEvidence] = Field(default_factory=list)
    confidence_score: float = 0.0
    confidence_breakdown: dict[str, float] | None = None
    extraction_status: str = "unavailable"
    pages_discovered: int = 0
    pages_crawled: int = 0
    pages_visited: int = 0
    duration_ms: int = 0
    token_usage: TokenUsage = Field(default_factory=TokenUsage)
    execution_trace: list[dict[str, Any]] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    intelligence: CompanyIntelligence | None = None
    error: StructuredError | None = None
    created_at: datetime
    started_at: datetime | None = None
    updated_at: datetime
    completed_at: datetime | None = None


class DailyActivityPoint(BaseModel):
    date: str
    jobs: int
    companies: int


class ProviderModelUsagePoint(BaseModel):
    provider: str | None = None
    model: str | None = None
    requests: int
    total_tokens: int


class AnalyticsResponse(BaseModel):
    """Database-backed aggregate research metrics."""

    total_jobs: int
    total_companies: int
    successful_domains: int
    failed_domains: int
    cancelled_domains: int = 0
    interrupted_jobs: int = 0
    partial_enrichment_domains: int = 0
    retried_executions: int = 0
    success_rate: float
    average_confidence: float
    average_duration_ms: float
    total_pages_crawled: int
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    llm_requests: int
    search_requests: int
    estimated_llm_cost_usd: float | None = None
    estimated_search_cost_usd: float | None = None
    currency: str = "USD"
    daily_activity: list[DailyActivityPoint] = Field(default_factory=list)
    provider_model_usage: list[ProviderModelUsagePoint] = Field(default_factory=list)


class SSEProgressPayload(BaseModel):
    """Structured SSE event payload."""

    event_id: int
    job_id: str
    attempt_number: int = 1
    domain: str | None = None
    stage: str
    message: str
    pages_visited: int = 0
    completed_domains: int = 0
    total_domains: int = 0
    timestamp: datetime
