"""Unit tests for Phase 5 adaptive LangGraph workflow, Tavily search, and cost tracking."""

import json

import pytest

from backend.app.agents.research_graph import AdaptiveResearchWorkflow
from backend.app.core.config import Settings
from backend.app.intelligence.llm_client import (
    PRICING_TABLE_SOURCE,
    LLMResponse,
    estimate_cost_usd,
)
from backend.app.intelligence.tavily_search import (
    create_search_client,
    enrich_missing_linkedin_profiles,
)
from backend.app.schemas.common import DomainStatus, FieldAvailability, PageCategory, TokenUsage
from backend.app.schemas.domain import CrawledPage
from backend.app.schemas.intelligence import CompanyIntelligence, LeadershipMember


class _FakeContext:
    async def close(self) -> None:
        return


class _FakeCrawler:
    def __init__(self, pages_by_url: dict[str, CrawledPage]) -> None:
        self._pages = pages_by_url
        self._allow_localhost = False

    async def _new_context(self) -> _FakeContext:
        return _FakeContext()

    async def fetch_page(
        self,
        context: object,
        url: str,
        domain: str,
        category: PageCategory = PageCategory.OTHER,
        *,
        scheduler: object = None,
    ) -> CrawledPage:
        return self._pages.get(
            url,
            CrawledPage(
                url=url,
                domain=domain,
                category=category,
                status_code=404,
                success=False,
                error_reason="HTTP 404",
            ),
        )


class _QueuedLLM:
    def __init__(self, responses: list[str], model: str = "gemini-2.5-flash") -> None:
        self._responses = list(responses)
        self._model = model
        self.call_count = 0

    async def generate_json(self, system_prompt: str, user_prompt: str) -> LLMResponse:
        self.call_count += 1
        text = self._responses.pop(0) if self._responses else "{}"
        cost = estimate_cost_usd(self._model, 1000, 200)
        return LLMResponse(
            raw_text=text,
            token_usage=TokenUsage(
                provider="gemini",
                model=self._model,
                prompt_tokens=1000,
                completion_tokens=200,
                total_tokens=1200,
                llm_requests=1,
                estimated_cost_usd=cost,
                pricing_source=PRICING_TABLE_SOURCE if cost is not None else None,
            ),
            provider="gemini",
            model=self._model,
        )


class _FakeSearchClient:
    def __init__(self, results_by_query: dict[str, list[dict[str, str]]]) -> None:
        self._results = results_by_query
        self.queries: list[str] = []

    async def search(self, query: str, *, max_results: int = 5) -> list[dict[str, str]]:
        self.queries.append(query)
        for key, items in self._results.items():
            if key.lower() in query.lower():
                return items[:max_results]
        return []


def test_pricing_distinguishes_known_from_unknown_model_cost() -> None:
    """Known models compute USD cost; unknown models return None (not 0.0)."""
    known = estimate_cost_usd("gemini-2.5-flash", 1_000_000, 1_000_000)
    assert known == 0.75
    assert estimate_cost_usd("unknown-future-model", 1000, 500) is None


@pytest.mark.asyncio
async def test_tavily_enrichment_validates_identity_and_rejects_ambiguous() -> None:
    """Tavily must validate name+company+/in/ URL and reject ambiguous or wrong matches."""
    assert create_search_client(Settings(_env_file=None, TAVILY_API_KEY=None)) is None

    intel = CompanyIntelligence(
        company_name="Acme",
        domain="acme.ai",
        leadership=[
            LeadershipMember(name="Alice Wong", role="CEO"),
            LeadershipMember(name="Bob Patel", role="CTO"),
            LeadershipMember(name="Cara Ambiguous", role="COO"),
        ],
        leadership_availability=FieldAvailability.AVAILABLE,
    )
    search_client = _FakeSearchClient(
        {
            "Alice Wong": [
                {
                    "url": "https://www.linkedin.com/company/acme",
                    "title": "Acme | LinkedIn",
                    "content": "Alice Wong is CEO at Acme.",
                },
                {
                    "url": "https://www.linkedin.com/in/alice-wong-acme/",
                    "title": "Alice Wong - CEO at Acme | LinkedIn",
                    "content": "Alice Wong leads Acme.",
                },
            ],
            "Bob Patel": [
                {
                    "url": "https://www.linkedin.com/in/bob-other-co",
                    "title": "Bob Patel - Engineer at OtherCorp",
                    "content": "Bob Patel works at OtherCorp.",
                }
            ],
            "Cara Ambiguous": [
                {
                    "url": "https://www.linkedin.com/in/cara-1",
                    "title": "Cara Ambiguous - COO at Acme",
                    "content": "Acme COO",
                },
                {
                    "url": "https://www.linkedin.com/in/cara-2",
                    "title": "Cara Ambiguous - COO at Acme",
                    "content": "Acme COO",
                },
            ],
        }
    )

    res = await enrich_missing_linkedin_profiles(intel, search_client)
    assert res.search_requests == 3
    assert res.profiles_enriched == 1
    assert res.intelligence.leadership is not None
    assert str(res.intelligence.leadership[0].linkedin_url) == "https://www.linkedin.com/in/alice-wong-acme"
    assert res.intelligence.leadership[1].linkedin_url is None
    assert res.intelligence.leadership[2].linkedin_url is None
    assert any(s.source_type == "tavily" for s in res.intelligence.sources)


@pytest.mark.asyncio
async def test_langgraph_adaptive_crawls_missing_leadership_and_enriches_linkedin() -> None:
    """When Round 1 lacks leadership, LangGraph adapts to crawl /team and enrich via Tavily."""
    pages = {
        "https://acme.ai/": CrawledPage(
            url="https://acme.ai/",
            domain="acme.ai",
            category=PageCategory.HOME,
            status_code=200,
            success=True,
            html_content=(
                "<html><body><main>"
                "<p>Acme builds cloud tools. Teams deploy faster with Acme.</p>"
                "<a href='/pricing'>Pricing</a>"
                "<a href='/product'>Product</a>"
                "</main></body></html>"
            ),
        ),
        "https://acme.ai/pricing": CrawledPage(
            url="https://acme.ai/pricing",
            domain="acme.ai",
            category=PageCategory.PRICING,
            status_code=200,
            success=True,
            html_content="<html><body><main><p>Pro plan $49/mo.</p></main></body></html>",
        ),
        "https://acme.ai/product": CrawledPage(
            url="https://acme.ai/product",
            domain="acme.ai",
            category=PageCategory.PRODUCT,
            status_code=200,
            success=True,
            html_content=(
                "<html><body><main><p>API monitoring platform.</p>"
                "<a href='/team'>Leadership Team</a>"
                "<a href='/contact'>Contact Us</a>"
                "</main></body></html>"
            ),
        ),
        "https://acme.ai/team": CrawledPage(
            url="https://acme.ai/team",
            domain="acme.ai",
            category=PageCategory.TEAM,
            status_code=200,
            success=True,
            html_content=(
                "<html><body><main>"
                "<p>Jane Doe — Co-Founder &amp; CEO</p>"
                "</main></body></html>"
            ),
        ),
        "https://acme.ai/contact": CrawledPage(
            url="https://acme.ai/contact",
            domain="acme.ai",
            category=PageCategory.CONTACT,
            status_code=200,
            success=True,
            html_content="<html><body><main><p>Email hello@acme.ai</p></main></body></html>",
        ),
    }

    round1_json = json.dumps(
        {
            "company_name": "Acme",
            "company_overview": "Acme builds cloud tools. Teams deploy faster with Acme.",
            "target_audience_icp": "Engineering teams",
            "contact_emails": [],
            "leadership": [],
            "source_urls": ["https://acme.ai/"],
        }
    )
    round2_json = json.dumps(
        {
            "company_name": "Acme",
            "company_overview": "Acme builds cloud tools. Teams deploy faster with Acme.",
            "target_audience_icp": "Engineering teams",
            "contact_emails": ["hello@acme.ai"],
            "leadership": [
                {
                    "name": "Jane Doe",
                    "role": "Co-Founder & CEO",
                    "linkedin_url": None,
                    "source_url": "https://acme.ai/team",
                }
            ],
            "source_urls": ["https://acme.ai/", "https://acme.ai/team"],
        }
    )

    llm = _QueuedLLM([round1_json, round2_json])
    search = _FakeSearchClient(
        {
            "Jane Doe": [
                {
                    "url": "https://www.linkedin.com/in/janedoe-acme",
                    "title": "Jane Doe - Co-Founder & CEO at Acme",
                    "content": "Jane Doe leads Acme.",
                }
            ]
        }
    )
    settings = Settings(
        _env_file=None,
        MAX_PAGES_PER_DOMAIN=5,
        RESPECT_ROBOTS_TXT=False,
    )
    workflow = AdaptiveResearchWorkflow(
        crawler=_FakeCrawler(pages),  # type: ignore[arg-type]
        llm_client=llm,
        search_client=search,
        settings=settings,
        max_steps=15,
    )

    res = await workflow.run_domain("acme.ai")
    assert res.status == DomainStatus.COMPLETED
    assert llm.call_count == 2
    assert res.token_usage.llm_requests == 2
    assert res.token_usage.search_requests == 1
    assert res.token_usage.estimated_cost_usd is not None
    assert res.intelligence is not None
    assert res.intelligence.leadership is not None
    assert str(res.intelligence.leadership[0].linkedin_url) == "https://www.linkedin.com/in/janedoe-acme"
    assert any(step["node"] == "enrich_linkedin" for step in res.execution_trace)


@pytest.mark.asyncio
async def test_langgraph_skips_llm_when_homepage_blocked() -> None:
    """Blocked homepage must terminate without wasting LLM or search calls."""
    pages = {
        "https://blocked.ai/": CrawledPage(
            url="https://blocked.ai/",
            domain="blocked.ai",
            category=PageCategory.HOME,
            status_code=403,
            success=False,
            error_reason="Blocked with HTTP 403",
        )
    }
    llm = _QueuedLLM([])
    settings = Settings(_env_file=None, MAX_PAGES_PER_DOMAIN=5, RESPECT_ROBOTS_TXT=False)
    workflow = AdaptiveResearchWorkflow(
        crawler=_FakeCrawler(pages),  # type: ignore[arg-type]
        llm_client=llm,
        search_client=None,
        settings=settings,
    )

    res = await workflow.run_domain("blocked.ai")
    assert res.status == DomainStatus.FAILED
    assert res.error is not None
    assert res.error.error_code == "HOMEPAGE_CRAWL_FAILED"
    assert llm.call_count == 0
    assert res.token_usage.llm_requests == 0
    assert res.token_usage.search_requests == 0
