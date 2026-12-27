"""Phase 5.1 regression tests for affiliation, Tavily owner check, pricing, and budgets."""

import asyncio
import json

import pytest

from backend.app.agents.research_graph import AdaptiveResearchWorkflow
from backend.app.core.config import Settings
from backend.app.intelligence.extractor import extract_intelligence_from_batch
from backend.app.intelligence.llm_client import (
    PRICING_TABLE_SOURCE,
    LLMResponse,
    estimate_cost_usd,
)
from backend.app.intelligence.tavily_search import enrich_missing_linkedin_profiles
from backend.app.processing.pipeline import preprocess_crawled_pages
from backend.app.schemas.common import FieldAvailability, PageCategory, TokenUsage
from backend.app.schemas.domain import CrawledPage
from backend.app.schemas.intelligence import CompanyIntelligence, LeadershipMember


class _FakeContext:
    async def close(self) -> None:
        return


class _FakeCrawler:
    def __init__(self, pages: dict[str, CrawledPage], *, slow_subpage_s: float = 0.0) -> None:
        self._pages = pages
        self._allow_localhost = False
        self._slow_subpage_s = slow_subpage_s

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
        if category != PageCategory.HOME and self._slow_subpage_s > 0:
            await asyncio.sleep(self._slow_subpage_s)
        return self._pages[url]


class _StubLLM:
    def __init__(self, responses: list[str], model: str = "gemini-3.5-flash-lite") -> None:
        self._responses = list(responses)
        self._model = model
        self.calls = 0

    async def generate_json(self, system_prompt: str, user_prompt: str) -> LLMResponse:
        self.calls += 1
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


class _StubSearch:
    def __init__(self, results: list[dict[str, str]]) -> None:
        self._results = results
        self.queries: list[str] = []

    async def search(self, query: str, *, max_results: int = 5) -> list[dict[str, str]]:
        self.queries.append(query)
        return self._results[:max_results]


@pytest.mark.asyncio
async def test_rejects_investors_and_external_org_roles_on_about_page() -> None:
    """External investors and external-org roles on ABOUT pages must be rejected."""
    html = """
    <html><body><main>
      <h1>About CloudCo</h1>
      <p>CloudCo builds Postgres infrastructure. Developers scale apps with CloudCo.</p>
      <p>Priya Nair — CloudCo Co-Founder &amp; CEO</p>
      <h2>Individual Investors</h2>
      <p>Ankit Jain — Infinitus Founder</p>
      <p>Guillermo Rauch — Vercel Founder</p>
      <p>Jason Warner — GitHub CTO</p>
      <p>Tracy Lane</p>
    </main></body></html>
    """
    pages = [
        CrawledPage(
            url="https://cloudco.dev/company",
            domain="cloudco.dev",
            category=PageCategory.ABOUT,
            status_code=200,
            success=True,
            html_content=html,
        )
    ]
    batch = preprocess_crawled_pages("cloudco.dev", pages, max_input_tokens=4000)
    payload = json.dumps(
        {
            "company_name": "CloudCo",
            "company_overview": (
                "CloudCo builds Postgres infrastructure. Developers scale apps with CloudCo."
            ),
            "target_audience_icp": "Developers",
            "contact_emails": [],
            "leadership": [
                {"name": "Priya Nair", "role": "Co-Founder & CEO", "source_url": "https://cloudco.dev/company"},
                {"name": "Ankit Jain", "role": "Infinitus Founder", "source_url": "https://cloudco.dev/company"},
                {"name": "Guillermo Rauch", "role": "Vercel Founder", "source_url": "https://cloudco.dev/company"},
                {"name": "Jason Warner", "role": "GitHub CTO", "source_url": "https://cloudco.dev/company"},
                {"name": "Tracy Lane", "role": None, "source_url": "https://cloudco.dev/company"},
            ],
            "source_urls": ["https://cloudco.dev/company"],
        }
    )
    outcome = await extract_intelligence_from_batch(batch, _StubLLM([payload]))
    leaders = outcome.intelligence.leadership or []
    assert [m.name for m in leaders] == ["Priya Nair"]


@pytest.mark.asyncio
async def test_tavily_rejects_incidental_interview_mention_of_different_owner() -> None:
    """Bob Patel's profile mentioning 'interviewing Alice Wong' must be rejected for Alice."""
    intel = CompanyIntelligence(
        company_name="Acme",
        domain="acme.ai",
        leadership=[LeadershipMember(name="Alice Wong", role="CEO")],
        leadership_availability=FieldAvailability.AVAILABLE,
    )
    search = _StubSearch(
        [
            {
                "url": "https://www.linkedin.com/in/bobpatel",
                "title": "Bob Patel - CTO at Acme | LinkedIn",
                "content": "Enjoyed interviewing Alice Wong, CEO of Acme, about our platform.",
            }
        ]
    )
    res = await enrich_missing_linkedin_profiles(intel, search)
    assert res.search_requests == 1
    assert res.profiles_enriched == 0
    assert res.intelligence.leadership is not None
    assert res.intelligence.leadership[0].linkedin_url is None


def test_gemini_3_5_flash_lite_pricing_and_zero_vs_unknown_cost() -> None:
    """Verify exact Gemini 3.5 Flash-Lite rates ($0.30/$2.50 per 1M) and zero vs unknown."""
    assert "ai.google.dev/gemini-api/docs/pricing" in PRICING_TABLE_SOURCE
    assert "2026-12-28" in PRICING_TABLE_SOURCE
    assert estimate_cost_usd("gemini-3.5-flash-lite", 1_000_000, 1_000_000) == 2.8
    assert estimate_cost_usd("gemini-3.5-flash-lite", 0, 0) == 0.0
    assert estimate_cost_usd("unknown-model-xyz", 1000, 500) is None


@pytest.mark.asyncio
async def test_strict_step_llm_search_and_timeout_budgets_enforced() -> None:
    """Workflow must never exceed max_steps=10 and must interrupt timeouts preserving state."""
    pages = {
        "https://acme.ai/": CrawledPage(
            url="https://acme.ai/",
            domain="acme.ai",
            category=PageCategory.HOME,
            status_code=200,
            success=True,
            html_content=(
                "<html><body><main>"
                "<p>Acme builds APIs. Developers use Acme daily.</p>"
                "<a href='/team'>Team</a>"
                "<a href='/contact'>Contact</a>"
                "</main></body></html>"
            ),
        ),
        "https://acme.ai/team": CrawledPage(
            url="https://acme.ai/team",
            domain="acme.ai",
            category=PageCategory.TEAM,
            status_code=200,
            success=True,
            html_content="<html><body><main><p>Jane Doe — CEO</p></main></body></html>",
        ),
        "https://acme.ai/contact": CrawledPage(
            url="https://acme.ai/contact",
            domain="acme.ai",
            category=PageCategory.CONTACT,
            status_code=200,
            success=True,
            html_content="<html><body><main><p>support@acme.ai</p></main></body></html>",
        ),
    }
    llm_json = json.dumps(
        {
            "company_name": "Acme",
            "company_overview": "Acme builds APIs. Developers use Acme daily.",
            "target_audience_icp": "Developers",
            "contact_emails": ["support@acme.ai"],
            "leadership": [],
            "source_urls": ["https://acme.ai/"],
        }
    )
    llm = _StubLLM([llm_json, llm_json])
    settings = Settings(_env_file=None, MAX_PAGES_PER_DOMAIN=6, RESPECT_ROBOTS_TXT=False)

    workflow = AdaptiveResearchWorkflow(
        crawler=_FakeCrawler(pages),  # type: ignore[arg-type]
        llm_client=llm,
        settings=settings,
        max_steps=10,
        max_llm_requests=1,
    )
    res = await workflow.run_domain("acme.ai")
    assert len(res.execution_trace) <= 10
    assert res.execution_trace[-1]["node"] == "finalize"
    assert res.token_usage.llm_requests <= 1
    assert res.intelligence is not None
    assert (res.intelligence.confidence_score or 0.0) <= 0.72

    # Timeout interruption test: slow subpage crawl times out cleanly without crashing.
    slow_workflow = AdaptiveResearchWorkflow(
        crawler=_FakeCrawler(pages, slow_subpage_s=0.5),  # type: ignore[arg-type]
        llm_client=_StubLLM([llm_json]),
        settings=settings,
        max_steps=10,
        timeout_budget_s=0.15,
    )
    slow_res = await slow_workflow.run_domain("acme.ai")
    assert len(slow_res.execution_trace) <= 10
    assert slow_res.execution_trace[-1]["node"] == "finalize"
