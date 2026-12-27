"""Tests for Pydantic v2 schemas and availability semantics."""

import pytest
from pydantic import ValidationError

from backend.app.schemas import (
    CleanedDocument,
    CompanyIntelligence,
    ContactInformation,
    CrawledPage,
    DiscoveredPage,
    DomainInput,
    DomainStatus,
    FieldAvailability,
    JobStatus,
    LeadershipMember,
    PageCategory,
    ResearchJob,
    ResearchProgressEvent,
    ResearchResult,
    SourceEvidence,
    StructuredError,
    TokenUsage,
)


def test_domain_input_auto_normalizes() -> None:
    """DomainInput should populate canonical domain from raw_input."""
    item = DomainInput(raw_input="https://www.supabase.com/database")
    assert item.domain == "supabase.com"


def test_company_intelligence_two_sentence_rule() -> None:
    """company_overview must be None or exactly two sentences."""
    valid = CompanyIntelligence(
        domain="postman.com",
        company_overview=(
            "Postman provides an API platform for building and using APIs. "
            "Engineering teams use it to design, test, and document services."
        ),
        confidence_score=0.9,
    )
    assert valid.company_overview is not None

    with pytest.raises(ValidationError):
        CompanyIntelligence(
            domain="postman.com",
            company_overview="Only one sentence here.",
        )

    with pytest.raises(ValidationError):
        CompanyIntelligence(
            domain="postman.com",
            company_overview="Sentence one. Sentence two. Sentence three.",
        )


def test_distinguishes_unavailable_from_confirmed_empty() -> None:
    """Schemas must distinguish unavailable (None) from confirmed empty ([])."""
    unavailable = ContactInformation()
    assert unavailable.emails is None
    assert unavailable.emails_availability == FieldAvailability.UNAVAILABLE

    confirmed_empty = ContactInformation(
        emails=[],
        emails_availability=FieldAvailability.CONFIRMED_EMPTY,
    )
    assert confirmed_empty.emails == []
    assert confirmed_empty.emails_availability == FieldAvailability.CONFIRMED_EMPTY


def test_confidence_score_bounds() -> None:
    """Confidence score must remain between 0 and 1."""
    with pytest.raises(ValidationError):
        CompanyIntelligence(domain="vapi.ai", confidence_score=1.2)

    with pytest.raises(ValidationError):
        CompanyIntelligence(domain="vapi.ai", confidence_score=-0.1)


def test_full_pipeline_schema_instantiation() -> None:
    """All pipeline schemas should instantiate and serialize cleanly."""
    discovered = DiscoveredPage(
        url="https://vapi.ai/about",
        domain="vapi.ai",
        category=PageCategory.ABOUT,
        priority_score=0.9,
    )
    crawled = CrawledPage(
        url=discovered.url,
        domain="vapi.ai",
        status_code=200,
        success=True,
        html_content="<html><body>Hello</body></html>",
    )
    cleaned = CleanedDocument(
        url=discovered.url,
        domain="vapi.ai",
        cleaned_text="Hello",
        char_count=5,
        estimated_tokens=2,
    )
    leader = LeadershipMember(
        name="Jordan Dearsley",
        role="Co-Founder & CEO",
        linkedin_url="https://www.linkedin.com/in/example",
    )
    evidence = SourceEvidence(
        url=discovered.url,
        page_category=PageCategory.ABOUT,
        field_name="leadership",
    )
    intel = CompanyIntelligence(
        company_name="Vapi",
        domain="vapi.ai",
        leadership=[leader],
        leadership_availability=FieldAvailability.AVAILABLE,
        sources=[evidence],
    )
    result = ResearchResult(
        domain="vapi.ai",
        status=DomainStatus.COMPLETED,
        intelligence=intel,
        pages_discovered=1,
        pages_crawled=1,
        token_usage=TokenUsage(provider="gemini", model="gemini-2.5-flash", total_tokens=150),
    )
    job = ResearchJob(domains=["vapi.ai"], status=JobStatus.COMPLETED, results=[result])
    event = ResearchProgressEvent(
        job_id=job.job_id,
        domain="vapi.ai",
        stage="extract",
        status="completed",
        message="Extraction finished",
        progress_pct=100.0,
    )
    err = StructuredError(error_code="TIMEOUT", message="Timed out", retryable=True)

    assert crawled.success is True
    assert cleaned.char_count == 5
    assert job.results[0].intelligence is not None
    assert event.progress_pct == 100.0
    assert err.retryable is True
