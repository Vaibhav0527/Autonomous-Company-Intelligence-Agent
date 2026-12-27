"""Phase 4.3 regression tests for testimonial exclusion, loop guards, and confidence."""

import json

import pytest
from pydantic import ValidationError

from backend.app.core.exceptions import IntelligenceExtractionError
from backend.app.intelligence.extractor import (
    _find_person_contexts,
    _slice_person_segment,
    extract_intelligence_from_batch,
)
from backend.app.intelligence.llm_client import LLMResponse
from backend.app.processing.pipeline import preprocess_crawled_pages
from backend.app.schemas.common import FieldAvailability, PageCategory, TokenUsage
from backend.app.schemas.domain import CrawledPage
from backend.app.schemas.intelligence import LeadershipMember


class _StubClient:
    def __init__(self, responses: list[str]) -> None:
        self._responses = list(responses)

    async def generate_json(self, system_prompt: str, user_prompt: str) -> LLMResponse:
        text = self._responses.pop(0) if self._responses else "{}"
        return LLMResponse(
            raw_text=text,
            token_usage=TokenUsage(
                provider="gemini",
                model="gemini-3.5-flash-lite",
                prompt_tokens=100,
                completion_tokens=40,
                total_tokens=140,
            ),
            provider="gemini",
            model="gemini-3.5-flash-lite",
        )


def test_whitespace_names_rejected_and_context_guards_terminate() -> None:
    """Whitespace-only names must fail validation and never loop in context helpers."""
    with pytest.raises(ValidationError):
        LeadershipMember(name="   ")

    assert _slice_person_segment("Alice Wong, CEO", "", set()) == []
    assert _slice_person_segment("Alice Wong, CEO", "   ", set()) == []
    assert _find_person_contexts("   ", ["Alice Wong, CEO"]) == []


@pytest.mark.asyncio
async def test_whitespace_leadership_name_from_llm_triggers_validation_error() -> None:
    """Whitespace-only name in LLM JSON must be rejected by _RawLeadershipItem."""
    pages = [
        CrawledPage(
            url="https://acme.ai/about",
            domain="acme.ai",
            category=PageCategory.ABOUT,
            status_code=200,
            success=True,
            html_content="<html><body><main><p>Acme builds tools.</p></main></body></html>",
        )
    ]
    batch = preprocess_crawled_pages("acme.ai", pages, max_input_tokens=4000)
    bad_payload = json.dumps(
        {
            "company_name": "Acme",
            "company_overview": "Acme builds tools. Teams use Acme daily.",
            "target_audience_icp": "Developers",
            "contact_emails": [],
            "leadership": [{"name": "   ", "role": "CEO"}],
            "source_urls": [],
        }
    )
    with pytest.raises(IntelligenceExtractionError):
        await extract_intelligence_from_batch(
            batch,
            _StubClient([bad_payload, bad_payload]),
            max_json_retries=1,
        )


@pytest.mark.asyncio
async def test_excludes_post_quote_customer_and_case_study_while_keeping_founder() -> None:
    """Exclude post-quote testimonial authors & customer-page execs; keep company founders."""
    home_html = """
    <html><body><main>
      <p>Acme builds voice AI for developers. Teams deploy voice agents globally.</p>
      <p>"When our customers call in, we went from zero to production in two weeks."</p>
      <p>Jason Customer</p>
      <p>VP of Product</p>
      <p>Acme's co-founder Priya Rao leads engineering at Acme.</p>
    </main></body></html>
    """
    customers_html = """
    <html><body><main>
      <p>Case Study: GlobalCorp scaled support with Acme.</p>
      <p>Marcus External, CTO</p>
    </main></body></html>
    """
    pages = [
        CrawledPage(
            url="https://acme.ai/",
            domain="acme.ai",
            category=PageCategory.HOME,
            status_code=200,
            success=True,
            html_content=home_html,
        ),
        CrawledPage(
            url="https://acme.ai/customers",
            domain="acme.ai",
            category=PageCategory.CUSTOMERS,
            status_code=200,
            success=True,
            html_content=customers_html,
        ),
    ]
    batch = preprocess_crawled_pages("acme.ai", pages, max_input_tokens=4000)

    payload = json.dumps(
        {
            "company_name": "Acme",
            "company_overview": (
                "Acme builds voice AI for developers. Teams deploy voice agents globally."
            ),
            "target_audience_icp": "Developers",
            "contact_emails": [],
            "leadership": [
                {"name": "Jason Customer", "role": "VP of Product", "source_url": "https://acme.ai/"},
                {
                    "name": "Marcus External",
                    "role": "CTO",
                    "source_url": "https://acme.ai/customers",
                },
                {"name": "Priya Rao", "role": "co-founder", "source_url": "https://acme.ai/"},
            ],
            "source_urls": ["https://acme.ai/"],
        }
    )
    outcome = await extract_intelligence_from_batch(batch, _StubClient([payload]))
    leaders = outcome.intelligence.leadership or []
    assert [m.name for m in leaders] == ["Priya Rao"]


@pytest.mark.asyncio
async def test_confidence_calibrated_when_leadership_and_linkedin_missing() -> None:
    """Missing leadership/LinkedIn must stay <= 0.85 even with many pages & citations."""
    pages = [
        CrawledPage(
            url=f"https://acme.ai/{slug}",
            domain="acme.ai",
            category=cat,
            status_code=200,
            success=True,
            html_content=(
                "<html><body><main>"
                "<p>Acme builds Postgres databases. Developers scale apps with Acme.</p>"
                "<p>Contact legal@acme.ai for inquiries.</p>"
                "</main></body></html>"
            ),
        )
        for slug, cat in (
            ("", PageCategory.HOME),
            ("about", PageCategory.ABOUT),
            ("contact", PageCategory.CONTACT),
            ("product", PageCategory.PRODUCT),
            ("pricing", PageCategory.PRICING),
        )
    ]
    batch = preprocess_crawled_pages("acme.ai", pages, max_input_tokens=6000)
    payload = json.dumps(
        {
            "company_name": "Acme",
            "company_overview": (
                "Acme builds Postgres databases. Developers scale apps with Acme."
            ),
            "target_audience_icp": "Developers",
            "contact_emails": ["legal@acme.ai"],
            "leadership": [],
            "source_urls": [str(d.url) for d in batch.documents],
        }
    )
    outcome = await extract_intelligence_from_batch(batch, _StubClient([payload]))
    intel = outcome.intelligence
    assert intel.leadership_availability == FieldAvailability.CONFIRMED_EMPTY
    assert intel.confidence_score is not None
    assert intel.confidence_score <= 0.85
