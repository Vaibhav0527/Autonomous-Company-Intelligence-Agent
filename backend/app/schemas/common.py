"""Shared enums, error schemas, token usage, and source evidence models."""

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field, HttpUrl


class FieldAvailability(StrEnum):
    """Distinguishes unavailable data from confirmed empty results."""

    AVAILABLE = "available"
    CONFIRMED_EMPTY = "confirmed_empty"
    UNAVAILABLE = "unavailable"


class JobStatus(StrEnum):
    """Lifecycle states for a multi-domain research job."""

    PENDING = "pending"
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    PARTIAL_FAILURE = "partial_failure"
    FAILED = "failed"
    CANCELLED = "cancelled"
    INTERRUPTED = "interrupted"


class DomainStatus(StrEnum):
    """Execution states for an individual company domain."""

    PENDING = "pending"
    DISCOVERING = "discovering"
    CRAWLING = "crawling"
    EXTRACTING = "extracting"
    COMPLETED = "completed"
    FAILED = "failed"


class PageCategory(StrEnum):
    """Semantic classification of discovered website pages."""

    HOME = "home"
    ABOUT = "about"
    TEAM = "team"
    CONTACT = "contact"
    PRICING = "pricing"
    PRODUCT = "product"
    CUSTOMERS = "customers"
    CAREERS = "careers"
    BLOG = "blog"
    OTHER = "other"


class StructuredError(BaseModel):
    """Machine-readable error payload for API responses, jobs, and per-domain failures."""

    error_code: str = Field(..., min_length=1, description="Stable error identifier.")
    message: str = Field(..., min_length=1, description="Human-readable error summary.")
    stage: str | None = Field(
        default=None,
        description="Pipeline stage where the error occurred (e.g., validation, crawl, extract).",
    )
    domain: str | None = Field(default=None, description="Affected normalized domain, if any.")
    retryable: bool = Field(default=False, description="Whether retrying may succeed.")
    details: dict[str, Any] = Field(default_factory=dict, description="Optional safe metadata.")
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))


class TokenUsage(BaseModel):
    """LLM and search usage with transparent, model-aware cost tracking."""

    provider: str | None = Field(default=None, description="LLM provider name (e.g., gemini).")
    model: str | None = Field(default=None, description="Model identifier used.")
    prompt_tokens: int = Field(default=0, ge=0)
    completion_tokens: int = Field(default=0, ge=0)
    total_tokens: int = Field(default=0, ge=0)
    llm_requests: int = Field(default=0, ge=0)
    search_requests: int = Field(default=0, ge=0)
    estimated_cost_usd: float | None = Field(
        default=None,
        ge=0.0,
        description="Estimated LLM API cost in USD; None if pricing is unknown.",
    )
    estimated_search_cost_usd: float | None = Field(
        default=None,
        ge=0.0,
        description="Estimated search API cost in USD; None if unknown, 0.0 if unused.",
    )
    currency: str = Field(default="USD", description="Billing currency for estimated costs.")
    pricing_source: str | None = Field(
        default=None,
        description="Source and date of the pricing table used for cost estimation.",
    )


class SourceEvidence(BaseModel):
    """Traceable citation linking an extracted field to a source URL."""

    url: HttpUrl
    page_category: PageCategory = PageCategory.OTHER
    field_name: str = Field(..., min_length=1, description="Target schema field supported.")
    excerpt: str | None = Field(
        default=None,
        max_length=500,
        description="Short supporting snippet from the cleaned source.",
    )
    source_type: str = Field(
        default="website",
        description="Origin of evidence (e.g., website, tavily).",
    )
