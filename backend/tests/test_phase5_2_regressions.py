"""Phase 5.2 regression tests: step budgets, research limits, Tavily discovery, and costs."""

import asyncio
import json

import pytest

from backend.app.agents.research_graph import AdaptiveResearchWorkflow
from backend.app.core.config import Settings
from backend.app.intelligence.llm_client import PRICING_TABLE_SOURCE, LLMResponse, estimate_cost_usd
from backend.app.intelligence.service import _aggregate_job_tokens
from backend.app.intelligence.tavily_search import discover_leadership_via_tavily
from backend.app.schemas.common import DomainStatus, FieldAvailability, PageCategory, TokenUsage
from backend.app.schemas.domain import CrawledPage
from backend.app.schemas.intelligence import CompanyIntelligence
from backend.app.schemas.job import ResearchResult


class _FakeContext:
    async def close(self) -> None:
        return


class _FakeCrawler:
    def __init__(self, pages_by_url: dict[str, CrawledPage], *, delay_s: float = 0.0) -> None:
        self._pages = pages_by_url
        self._allow_localhost = False
        self._delay_s = delay_s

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
        if self._delay_s > 0:
            await asyncio.sleep(self._delay_s)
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
    def __init__(self, responses: list[str], model: str = "gemini-3.5-flash-lite") -> None:
        self._responses = list(responses)
        self._model = model
        self.call_count = 0

    async def generate_json(self, system_prompt: str, user_prompt: str) -> LLMResponse:
        self.call_count += 1
        text = self._responses.pop(0) if self._responses else "{}"
        cost = estimate_cost_usd(self._model, 1234, 321)
        return LLMResponse(
            raw_text=text,
            token_usage=TokenUsage(
                provider="gemini",
                model=self._model,
                prompt_tokens=1234,
                completion_tokens=321,
                total_tokens=1555,
                llm_requests=1,
                estimated_cost_usd=cost,
                pricing_source=PRICING_TABLE_SOURCE if cost is not None else None,
            ),
            provider="gemini",
            model=self._model,
        )


class _FakeSearchClient:
    def __init__(self, items: list[dict[str, str]]) -> None:
        self._items = items
        self.queries: list[str] = []

    async def search(self, query: str, *, max_results: int = 5) -> list[dict[str, str]]:
        self.queries.append(query)
        return self._items[:max_results]


def _adaptive_fixture_pages() -> dict[str, CrawledPage]:
    return {
        "https://acme.ai/": CrawledPage(
            url="https://acme.ai/",
            domain="acme.ai",
            category=PageCategory.HOME,
            status_code=200,
            success=True,
            html_content=(
                "<html><body><h1>Acme AI</h1>"
                "<p>Acme AI builds cloud data pipelines. It serves enterprise teams.</p>"
                "<a href='/pricing'>Pricing</a>"
                "<a href='/product'>Product</a>"
                "</body></html>"
            ),
            visible_text="Acme AI builds cloud data pipelines. It serves enterprise teams.",
        ),
        "https://acme.ai/pricing": CrawledPage(
            url="https://acme.ai/pricing",
            domain="acme.ai",
            category=PageCategory.PRICING,
            status_code=200,
            success=True,
            html_content="<html><body><h2>Pricing</h2><p>Pro plan $49/mo.</p></body></html>",
            visible_text="Pricing Pro plan $49/mo.",
        ),
        "https://acme.ai/product": CrawledPage(
            url="https://acme.ai/product",
            domain="acme.ai",
            category=PageCategory.PRODUCT,
            status_code=200,
            success=True,
            html_content=(
                "<html><body><h2>Platform</h2><p>Fast SQL analytics.</p>"
                "<a href='/team'>Team</a>"
                "</body></html>"
            ),
            visible_text="Platform Fast SQL analytics.",
        ),
        "https://acme.ai/team": CrawledPage(
            url="https://acme.ai/team",
            domain="acme.ai",
            category=PageCategory.TEAM,
            status_code=200,
            success=True,
            html_content=(
                "<html><body><h2>Leadership</h2>"
                "<p>Alice Wong, CEO & Co-founder at Acme AI</p>"
                "<p>Contact: hello@acme.ai</p>"
                "</body></html>"
            ),
            visible_text=(
                "Leadership Alice Wong, CEO & Co-founder at Acme AI Contact: hello@acme.ai"
            ),
        ),
    }


def test_settings_defaults_phase5_2() -> None:
    """Default MAX_AGENT_STEPS is 15 and LLM_MODEL is gemini-3.5-flash-lite."""
    cfg = Settings(_env_file=None)
    assert cfg.MAX_AGENT_STEPS == 15
    assert cfg.LLM_MODEL == "gemini-3.5-flash-lite"


@pytest.mark.asyncio
@pytest.mark.parametrize("budget", [7, 10, 11, 12, 13, 15])
async def test_step_budgets_never_exceed_configured_limit(budget: int) -> None:
    """Workflow must strictly respect max_steps across 7, 10, 11, 12, 13, and 15."""
    round1_json = json.dumps(
        {
            "company_name": "Acme AI",
            "company_overview": "Acme AI builds cloud data pipelines. It serves enterprise teams.",
            "target_audience_icp": "Enterprise data teams",
            "contact_emails": [],
            "leadership": [],
            "source_urls": ["https://acme.ai/"],
        }
    )
    round2_json = json.dumps(
        {
            "company_name": "Acme AI",
            "company_overview": "Acme AI builds cloud data pipelines. It serves enterprise teams.",
            "target_audience_icp": "Enterprise data teams",
            "contact_emails": ["hello@acme.ai"],
            "leadership": [
                {"name": "Alice Wong", "role": "CEO & Co-founder", "linkedin_url": None}
            ],
            "source_urls": ["https://acme.ai/team"],
        }
    )
    llm = _QueuedLLM([round1_json, round2_json])
    search = _FakeSearchClient(
        [
            {
                "url": "https://www.linkedin.com/in/alicewong",
                "title": "Alice Wong - CEO & Co-founder at Acme AI | LinkedIn",
                "content": "CEO & Co-founder at Acme AI.",
            }
        ]
    )
    cfg = Settings(_env_file=None, RESPECT_ROBOTS_TXT=False)
    workflow = AdaptiveResearchWorkflow(
        crawler=_FakeCrawler(_adaptive_fixture_pages()),
        llm_client=llm,
        search_client=search,
        settings=cfg,
        max_steps=budget,
    )
    # max_pages=5 reserves slots so round 1 leaves /team for adaptive round 2.
    res = await workflow.run_domain("acme.ai", max_pages=5)
    assert res.status == DomainStatus.COMPLETED
    assert len(res.execution_trace) <= budget
    if budget >= 13:
        assert res.intelligence is not None
        assert res.intelligence.leadership
        assert str(res.intelligence.leadership[0].linkedin_url) == "https://www.linkedin.com/in/alicewong"
    if budget == 12:
        # Must stop at 12 without spilling into 13 for Tavily.
        assert len(res.execution_trace) == 12
        assert res.token_usage.search_requests == 0


@pytest.mark.asyncio
async def test_max_depth_1_prevents_second_crawl_round() -> None:
    """Setting max_depth=1 prevents adaptive round-2 crawling even with 15-step budget."""
    round1_json = json.dumps(
        {
            "company_name": "Acme AI",
            "company_overview": "Acme AI builds cloud data pipelines. It serves enterprise teams.",
            "target_audience_icp": "Enterprise data teams",
            "contact_emails": [],
            "leadership": [],
            "source_urls": ["https://acme.ai/"],
        }
    )
    llm = _QueuedLLM([round1_json])
    cfg = Settings(_env_file=None, RESPECT_ROBOTS_TXT=False)
    workflow = AdaptiveResearchWorkflow(
        crawler=_FakeCrawler(_adaptive_fixture_pages()),
        llm_client=llm,
        search_client=None,
        settings=cfg,
        max_steps=15,
        max_depth=1,
    )
    res = await workflow.run_domain("acme.ai", max_pages=5)
    assert res.status == DomainStatus.COMPLETED
    assert llm.call_count == 1
    assert any("reason=max_crawl_depth" in step["outcome"] for step in res.execution_trace)


@pytest.mark.asyncio
async def test_timeout_budget_enforced_across_workflow() -> None:
    """Tight overall timeout_budget_s interrupts slow crawling without crashing."""
    cfg = Settings(_env_file=None, RESPECT_ROBOTS_TXT=False)
    workflow = AdaptiveResearchWorkflow(
        crawler=_FakeCrawler(_adaptive_fixture_pages(), delay_s=0.3),
        llm_client=_QueuedLLM(["{}"]),
        settings=cfg,
        timeout_budget_s=0.1,
    )
    res = await workflow.run_domain("acme.ai", max_pages=5)
    assert res.status == DomainStatus.FAILED
    assert res.error is not None
    assert res.error.error_code == "TIMEOUT_BUDGET_EXCEEDED"


@pytest.mark.asyncio
async def test_tavily_founder_discovery_rejects_investors_and_other_orgs() -> None:
    """Missing-founder Tavily discovery validates company affiliation and rejects investors."""
    intel = CompanyIntelligence(
        company_name="Acme AI",
        domain="acme.ai",
        leadership=[],
        leadership_availability=FieldAvailability.CONFIRMED_EMPTY,
    )
    search = _FakeSearchClient(
        [
            {
                "url": "https://www.linkedin.com/in/ivaninvestor",
                "title": "Ivan Investor - Angel Investor at Acme AI | LinkedIn",
                "content": "Investor in Acme AI and other startups.",
            },
            {
                "url": "https://www.linkedin.com/in/otherceo",
                "title": "Sam Other - CEO at OtherCorp | LinkedIn",
                "content": "Previously mentioned Acme AI on a podcast.",
            },
            {
                "url": "https://www.linkedin.com/in/alicewong",
                "title": "Alice Wong - Co-Founder & CEO at Acme AI | LinkedIn",
                "content": "Co-Founder & CEO at Acme AI.",
            },
        ]
    )
    out = await discover_leadership_via_tavily(intel, search, max_searches=2)
    assert out.search_requests == 1
    assert out.estimated_search_cost_usd is None
    assert [m.name for m in out.intelligence.leadership] == ["Alice Wong"]
    assert str(out.intelligence.leadership[0].linkedin_url) == "https://www.linkedin.com/in/alicewong"
    assert out.intelligence.leadership_availability == FieldAvailability.AVAILABLE


def test_aggregate_costs_use_unrounded_intermediates_and_zero_search_cost() -> None:
    """Aggregate job cost sums unrounded values and reports 0.0 when 0 searches occurred."""
    r1 = ResearchResult(
        domain="a.com",
        status=DomainStatus.COMPLETED,
        token_usage=TokenUsage(
            provider="gemini",
            model="gemini-3.5-flash-lite",
            prompt_tokens=1,
            completion_tokens=1,
            total_tokens=2,
            llm_requests=1,
            search_requests=0,
            estimated_cost_usd=0.0,
            estimated_search_cost_usd=0.0,
        ),
    )
    r2 = ResearchResult(
        domain="b.com",
        status=DomainStatus.COMPLETED,
        token_usage=TokenUsage(
            provider="gemini",
            model="gemini-3.5-flash-lite",
            prompt_tokens=2,
            completion_tokens=2,
            total_tokens=4,
            llm_requests=1,
            search_requests=0,
            estimated_cost_usd=0.0,
            estimated_search_cost_usd=0.0,
        ),
    )
    agg = _aggregate_job_tokens([r1, r2])
    # Exact: (3 * 0.30 + 3 * 2.50) / 1_000_000 = 8.4e-06 (would be 0.0 if rounded to 6 per domain)
    assert agg.estimated_cost_usd == 8.4e-06
    assert agg.estimated_search_cost_usd == 0.0
