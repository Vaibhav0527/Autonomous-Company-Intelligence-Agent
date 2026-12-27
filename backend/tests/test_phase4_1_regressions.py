"""Phase 4.1 regression tests for strict leadership grounding, email preservation, and schemas."""

import json

import pytest
from pydantic import BaseModel

from backend.app.core.exceptions import IntelligenceExtractionError
from backend.app.crawler.playwright_crawler import DomainCrawlResult
from backend.app.intelligence.extractor import extract_intelligence_from_batch
from backend.app.intelligence.llm_client import LLMResponse
from backend.app.intelligence.service import extract_domain_from_crawl
from backend.app.processing.pipeline import preprocess_crawled_pages
from backend.app.schemas.common import DomainStatus, FieldAvailability, PageCategory, TokenUsage
from backend.app.schemas.domain import CrawledPage


class _SchemaAwareStubLLMClient:
    """Stub LLM client that records response_schema and returns queued JSON responses."""

    def __init__(self, responses: list[str]) -> None:
        self._responses = list(responses)
        self.schemas_seen: list[type[BaseModel] | None] = []

    async def generate_json(
        self,
        system_prompt: str,
        user_prompt: str,
        *,
        response_schema: type[BaseModel] | None = None,
    ) -> LLMResponse:
        self.schemas_seen.append(response_schema)
        text = self._responses.pop(0) if self._responses else "{}"
        return LLMResponse(
            raw_text=text,
            token_usage=TokenUsage(
                provider="gemini",
                model="gemini-2.5-flash",
                prompt_tokens=120,
                completion_tokens=40,
                total_tokens=160,
            ),
            provider="gemini",
            model="gemini-2.5-flash",
        )


def _leadership_batch():
    html = """
    <html><body><main>
      <h1>About Acme</h1>
      <p>Acme builds developer analytics software. Engineering teams use Acme daily.</p>
      <p>Target audience: B2B SaaS engineering organizations.</p>
      <p>Reach us at hello@acme.ai or sales@acme.ai.</p>
      <blockquote>
        "Acme is essential for us." — Ravi Singh, VP of Engineering
      </blockquote>
      <div class="leader-card">
        <span>Alice Wong — CEO</span>
        <a href="https://www.linkedin.com/in/alicewong">LinkedIn</a>
      </div>
      <div class="leader-card">
        <span>Bob Patel — CTO</span>
        <a href="https://www.linkedin.com/in/bobpatel">LinkedIn</a>
      </div>
    </main></body></html>
    """
    pages = [
        CrawledPage(
            url="https://acme.ai/about",
            domain="acme.ai",
            category=PageCategory.ABOUT,
            status_code=200,
            success=True,
            html_content=html,
        )
    ]
    return preprocess_crawled_pages("acme.ai", pages, max_input_tokens=4000)


@pytest.mark.asyncio
async def test_leadership_grounding_rejects_partial_names_wrong_roles_and_swapped_urls() -> None:
    """Reject partial-name collisions, wrong person-role pairings, and swapped LinkedIn URLs."""
    batch = _leadership_batch()
    payload = json.dumps(
        {
            "company_name": "Acme",
            "company_overview": (
                "Acme builds developer analytics software. Engineering teams use Acme daily."
            ),
            "target_audience_icp": "B2B SaaS engineering organizations",
            "contact_emails": ["hello@acme.ai"],
            "contact_page_url": None,
            "leadership": [
                {
                    "name": "Alice Invented",
                    "role": "President",
                    "linkedin_url": None,
                    "source_url": "https://acme.ai/about",
                },
                {
                    "name": "Alice Wong",
                    "role": "CFO",
                    "linkedin_url": "https://www.linkedin.com/in/bobpatel",
                    "source_url": "https://acme.ai/about",
                },
                {
                    "name": "Bob Patel",
                    "role": "CTO",
                    "linkedin_url": "https://www.linkedin.com/in/bobpatel",
                    "source_url": "https://acme.ai/about",
                },
                {
                    "name": "Ravi Singh",
                    "role": "VP of Engineering",
                    "linkedin_url": None,
                    "source_url": "https://acme.ai/about",
                },
            ],
            "source_urls": ["https://acme.ai/about"],
        }
    )
    client = _SchemaAwareStubLLMClient([payload])
    outcome = await extract_intelligence_from_batch(batch, client)

    assert client.schemas_seen[0] is not None
    intel = outcome.intelligence
    assert intel.leadership is not None
    names = [m.name for m in intel.leadership]
    assert "Alice Invented" not in names
    assert "Ravi Singh" not in names
    assert names == ["Alice Wong", "Bob Patel"]

    alice = intel.leadership[0]
    assert alice.role is None  # CFO rejected
    assert alice.linkedin_url is None  # Bob Patel's URL rejected

    bob = intel.leadership[1]
    assert bob.role == "CTO"
    assert str(bob.linkedin_url) == "https://www.linkedin.com/in/bobpatel"
    assert outcome.hallucinations_stripped >= 4


@pytest.mark.asyncio
async def test_deterministic_emails_preserved_when_llm_returns_empty_or_null() -> None:
    """Known deterministic emails must never be dropped or marked confirmed_empty."""
    batch = _leadership_batch()
    for llm_emails in ([], None):
        payload = json.dumps(
            {
                "company_name": "Acme",
                "company_overview": (
                    "Acme builds developer analytics software. Engineering teams use Acme daily."
                ),
                "target_audience_icp": "B2B SaaS engineering organizations",
                "contact_emails": llm_emails,
                "leadership": [],
                "source_urls": ["https://acme.ai/about"],
            }
        )
        client = _SchemaAwareStubLLMClient([payload])
        outcome = await extract_intelligence_from_batch(batch, client)
        ci = outcome.intelligence.contact_info
        assert ci is not None
        assert ci.emails_availability == FieldAvailability.AVAILABLE
        assert [str(e) for e in (ci.emails or [])] == ["hello@acme.ai", "sales@acme.ai"]


@pytest.mark.asyncio
async def test_strict_schema_rejects_unrelated_and_extra_fields() -> None:
    """Unrelated JSON like {'wrong_field': 1} or extra keys must be rejected."""
    batch = _leadership_batch()
    client = _SchemaAwareStubLLMClient(
        [
            json.dumps({"wrong_field": 1}),
            json.dumps(
                {
                    "company_name": "Acme",
                    "company_overview": None,
                    "target_audience_icp": None,
                    "contact_emails": None,
                    "leadership": None,
                    "source_urls": [],
                    "unexpected_extra": "boom",
                }
            ),
        ]
    )
    with pytest.raises(IntelligenceExtractionError) as exc_info:
        await extract_intelligence_from_batch(batch, client, max_json_retries=1)
    assert exc_info.value.error_code == "INVALID_LLM_OUTPUT"


@pytest.mark.asyncio
async def test_unavailable_extraction_is_not_reported_as_completed_success() -> None:
    """All-unavailable extraction must have 0 confidence and map to DomainStatus.FAILED."""
    crawl = DomainCrawlResult(
        domain="acme.ai",
        homepage_success=True,
        crawled_pages=[
            CrawledPage(
                url="https://acme.ai/",
                domain="acme.ai",
                category=PageCategory.HOME,
                status_code=200,
                success=True,
                html_content="<html><body><main><p>Coming soon.</p></main></body></html>",
            )
        ],
    )
    unavailable_json = json.dumps(
        {
            "company_name": None,
            "company_overview": None,
            "target_audience_icp": None,
            "contact_emails": None,
            "leadership": None,
            "source_urls": [],
        }
    )
    client = _SchemaAwareStubLLMClient([unavailable_json])
    res = await extract_domain_from_crawl(crawl, client)

    assert res.status == DomainStatus.FAILED
    assert res.error is not None
    assert res.error.error_code == "EXTRACTION_UNAVAILABLE"
    assert res.intelligence is not None
    assert res.intelligence.extraction_status == "unavailable"
    assert res.intelligence.confidence_score == 0.0
