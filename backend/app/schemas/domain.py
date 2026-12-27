"""Schemas for domain inputs, page discovery, crawling, and content cleaning."""

from datetime import UTC, datetime

from pydantic import BaseModel, Field, HttpUrl, field_validator

from backend.app.schemas.common import PageCategory, SourceEvidence
from backend.app.utils.domain import validate_domain


class DomainInput(BaseModel):
    """Validated and normalized company domain input."""

    raw_input: str = Field(..., min_length=1, description="Original user-supplied domain or URL.")
    domain: str | None = Field(
        default=None,
        description="Canonical normalized domain (computed automatically if omitted).",
    )

    @field_validator("raw_input")
    @classmethod
    def _strip_raw(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("raw_input cannot be blank.")
        return cleaned

    def model_post_init(self, __context: object) -> None:
        normalized = validate_domain(self.domain if self.domain is not None else self.raw_input)
        object.__setattr__(self, "domain", normalized)


class ResearchBatchRequest(BaseModel):
    """API request payload for submitting one or more company domains."""

    domains: list[str] = Field(..., min_length=1, max_length=25)
    max_pages_per_domain: int | None = Field(default=None, ge=1, le=100)


class DiscoveredPage(BaseModel):
    """Candidate URL discovered from homepage links, sitemap, or navigation."""

    url: HttpUrl
    domain: str = Field(..., min_length=1)
    category: PageCategory = PageCategory.OTHER
    priority_score: float = Field(default=0.5, ge=0.0, le=1.0)
    anchor_text: str | None = None
    discovered_from: str = Field(default="homepage")


class CrawledPage(BaseModel):
    """Raw page fetch outcome including HTTP status, timing, rendered HTML, and signals."""

    url: HttpUrl
    final_url: HttpUrl | None = None
    domain: str = Field(..., min_length=1)
    category: PageCategory = PageCategory.OTHER
    status_code: int | None = Field(default=None, ge=100, le=599)
    success: bool = False
    html_content: str | None = None
    title: str | None = None
    meta_description: str | None = None
    visible_text: str | None = None
    html_regions: dict[str, str] = Field(default_factory=dict)
    mailto_links: list[str] = Field(default_factory=list)
    linkedin_links: list[str] = Field(default_factory=list)
    retry_count: int = Field(default=0, ge=0)
    error_reason: str | None = None
    fetch_method: str = Field(default="playwright")
    elapsed_ms: int | None = Field(default=None, ge=0)
    crawled_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class CleanedDocument(BaseModel):
    """Boilerplate-stripped, token-budgeted page text ready for LLM extraction."""

    url: HttpUrl
    domain: str = Field(..., min_length=1)
    category: PageCategory = PageCategory.OTHER
    title: str | None = None
    cleaned_text: str = Field(default="")
    char_count: int = Field(default=0, ge=0)
    raw_html_chars: int = Field(default=0, ge=0)
    reduction_pct: float = Field(default=0.0, ge=0.0, le=100.0)
    estimated_tokens: int = Field(default=0, ge=0)
    token_count_method: str = Field(default="approximate")
    token_count_approximate: bool = Field(default=True)
    relevance_score: float = Field(default=0.5, ge=0.0, le=1.0)
    truncated: bool = False
    untrusted_source: bool = Field(default=True)
    content_sections: list[str] = Field(default_factory=list)
    extracted_emails: list[str] = Field(default_factory=list)
    extracted_linkedin_urls: list[HttpUrl] = Field(default_factory=list)
    evidence: list[SourceEvidence] = Field(default_factory=list)
