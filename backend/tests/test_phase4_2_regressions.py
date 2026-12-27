"""Phase 4.2 regression tests for person-bounded leadership context verification."""

import json

import pytest

from backend.app.intelligence.extractor import extract_intelligence_from_batch
from backend.app.intelligence.llm_client import LLMResponse
from backend.app.processing.pipeline import preprocess_crawled_pages
from backend.app.schemas.common import PageCategory, TokenUsage
from backend.app.schemas.domain import CrawledPage


class _StubClient:
    def __init__(self, response_json: str) -> None:
        self._response_json = response_json

    async def generate_json(self, system_prompt: str, user_prompt: str) -> LLMResponse:
        return LLMResponse(
            raw_text=self._response_json,
            token_usage=TokenUsage(
                provider="gemini",
                model="gemini-2.5-flash",
                prompt_tokens=100,
                completion_tokens=40,
                total_tokens=140,
            ),
            provider="gemini",
            model="gemini-2.5-flash",
        )


@pytest.mark.asyncio
async def test_adjacent_lines_do_not_cross_person_boundaries() -> None:
    """Alice Wong, CEO followed by Bob Patel, CTO + LinkedIn must not leak CTO/URL to Alice."""
    html = """
    <html><body><main>
      <p>Acme builds developer tools. Engineering teams use Acme daily.</p>
      <p>Alice Wong, CEO</p>
      <p>Bob Patel, CTO <a href="https://www.linkedin.com/in/bobpatel">LinkedIn</a></p>
    </main></body></html>
    """
    pages = [
        CrawledPage(
            url="https://acme.ai/team",
            domain="acme.ai",
            category=PageCategory.TEAM,
            status_code=200,
            success=True,
            html_content=html,
        )
    ]
    batch = preprocess_crawled_pages("acme.ai", pages, max_input_tokens=4000)

    payload = json.dumps(
        {
            "company_name": "Acme",
            "company_overview": (
                "Acme builds developer tools. Engineering teams use Acme daily."
            ),
            "target_audience_icp": "Engineering teams",
            "contact_emails": [],
            "leadership": [
                {
                    "name": "Alice Wong",
                    "role": "CTO",
                    "linkedin_url": "https://www.linkedin.com/in/bobpatel",
                    "source_url": "https://acme.ai/team",
                },
                {
                    "name": "Bob Patel",
                    "role": "CTO",
                    "linkedin_url": "https://www.linkedin.com/in/bobpatel",
                    "source_url": "https://acme.ai/team",
                },
            ],
            "source_urls": ["https://acme.ai/team"],
        }
    )
    outcome = await extract_intelligence_from_batch(batch, _StubClient(payload))
    leaders = outcome.intelligence.leadership or []
    assert len(leaders) == 2

    alice = leaders[0]
    assert alice.name == "Alice Wong"
    assert alice.role is None
    assert alice.linkedin_url is None

    bob = leaders[1]
    assert bob.name == "Bob Patel"
    assert bob.role == "CTO"
    assert str(bob.linkedin_url) == "https://www.linkedin.com/in/bobpatel"
    assert outcome.hallucinations_stripped >= 2


@pytest.mark.asyncio
async def test_same_line_multiple_executives_stay_isolated() -> None:
    """Multiple executives on the same line must keep distinct roles and LinkedIn URLs."""
    html = """
    <html><body><main>
      <p>Acme builds developer tools. Engineering teams use Acme daily.</p>
      <p>Alice Wong, CEO; Bob Patel, CTO https://www.linkedin.com/in/bobpatel</p>
    </main></body></html>
    """
    pages = [
        CrawledPage(
            url="https://acme.ai/team",
            domain="acme.ai",
            category=PageCategory.TEAM,
            status_code=200,
            success=True,
            html_content=html,
        )
    ]
    batch = preprocess_crawled_pages("acme.ai", pages, max_input_tokens=4000)

    swapped_payload = json.dumps(
        {
            "company_name": "Acme",
            "company_overview": (
                "Acme builds developer tools. Engineering teams use Acme daily."
            ),
            "target_audience_icp": "Engineering teams",
            "contact_emails": [],
            "leadership": [
                {
                    "name": "Alice Wong",
                    "role": "CTO",
                    "linkedin_url": "https://www.linkedin.com/in/bobpatel",
                    "source_url": "https://acme.ai/team",
                },
                {
                    "name": "Bob Patel",
                    "role": "CTO",
                    "linkedin_url": "https://www.linkedin.com/in/bobpatel",
                    "source_url": "https://acme.ai/team",
                },
            ],
            "source_urls": ["https://acme.ai/team"],
        }
    )
    outcome = await extract_intelligence_from_batch(batch, _StubClient(swapped_payload))
    leaders = outcome.intelligence.leadership or []
    assert leaders[0].name == "Alice Wong"
    assert leaders[0].role is None
    assert leaders[0].linkedin_url is None
    assert leaders[1].name == "Bob Patel"
    assert leaders[1].role == "CTO"
    assert str(leaders[1].linkedin_url) == "https://www.linkedin.com/in/bobpatel"

    # Also verify confidence is lower when hallucinations are stripped vs clean extraction.
    clean_payload = json.dumps(
        {
            "company_name": "Acme",
            "company_overview": (
                "Acme builds developer tools. Engineering teams use Acme daily."
            ),
            "target_audience_icp": "Engineering teams",
            "contact_emails": [],
            "leadership": [
                {
                    "name": "Alice Wong",
                    "role": "CEO",
                    "linkedin_url": None,
                    "source_url": "https://acme.ai/team",
                },
                {
                    "name": "Bob Patel",
                    "role": "CTO",
                    "linkedin_url": "https://www.linkedin.com/in/bobpatel",
                    "source_url": "https://acme.ai/team",
                },
            ],
            "source_urls": ["https://acme.ai/team"],
        }
    )
    clean_outcome = await extract_intelligence_from_batch(batch, _StubClient(clean_payload))
    assert clean_outcome.intelligence.leadership is not None
    assert clean_outcome.intelligence.leadership[0].role == "CEO"
    assert (outcome.intelligence.confidence_score or 0.0) < (
        clean_outcome.intelligence.confidence_score or 0.0
    )
