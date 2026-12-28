"""Schemas for research results, multi-domain jobs, and progress events."""

from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field

from backend.app.schemas.common import DomainStatus, JobStatus, StructuredError, TokenUsage
from backend.app.schemas.intelligence import CompanyIntelligence


class ResearchResult(BaseModel):
    """Per-domain research outcome, supporting independent failure handling."""

    domain: str = Field(..., min_length=1)
    status: DomainStatus = DomainStatus.PENDING
    intelligence: CompanyIntelligence | None = None
    pages_discovered: int = Field(default=0, ge=0)
    pages_crawled: int = Field(default=0, ge=0)
    pages_visited: int = Field(default=0, ge=0)
    duration_ms: int = Field(default=0, ge=0)
    token_usage: TokenUsage = Field(default_factory=TokenUsage)
    execution_trace: list[dict[str, Any]] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    error: StructuredError | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None


class ResearchJob(BaseModel):
    """Top-level job tracking multiple domains and aggregate usage."""

    job_id: str = Field(default_factory=lambda: str(uuid4()))
    domains: list[str] = Field(..., min_length=1)
    status: JobStatus = JobStatus.PENDING
    results: list[ResearchResult] = Field(default_factory=list)
    total_token_usage: TokenUsage = Field(default_factory=TokenUsage)
    error: StructuredError | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class ResearchProgressEvent(BaseModel):
    """Incremental progress event emitted during autonomous research."""

    job_id: str = Field(..., min_length=1)
    domain: str | None = None
    stage: str = Field(..., min_length=1)
    status: str = Field(..., min_length=1)
    message: str = Field(..., min_length=1)
    progress_pct: float | None = Field(default=None, ge=0.0, le=100.0)
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
