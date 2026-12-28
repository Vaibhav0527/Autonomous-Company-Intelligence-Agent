"""Phase 8.1 regression tests: leadership extraction, official-domain search, CLI import."""

import json
from pathlib import Path

import pytest

from backend.app.cli import main as cli_main
from backend.app.database.repository import ResearchRepository
from backend.app.database.session import init_db
from backend.app.intelligence.extractor import extract_intelligence_from_batch
from backend.app.intelligence.llm_client import LLMResponse
from backend.app.intelligence.tavily_search import (
    discover_leadership_via_tavily,
    enrich_missing_linkedin_profiles,
)
from backend.app.processing.pipeline import preprocess_crawled_pages
from backend.app.schemas.common import FieldAvailability, PageCategory, TokenUsage
from backend.app.schemas.domain import CrawledPage
from backend.app.schemas.intelligence import CompanyIntelligence, LeadershipMember
from backend.app.schemas.job import ResearchJob, ResearchResult


class _StubLLM:
    def __init__(self, payload: dict[str, object]) -> None:
        self._payload = payload

    async def generate_json(self, system_prompt: str, user_prompt: str) -> LLMResponse:
        return LLMResponse(
            raw_text=json.dumps(self._payload),
            token_usage=TokenUsage(
                provider="gemini",
                model="gemini-3.5-flash-lite",
                prompt_tokens=200,
                completion_tokens=50,
                total_tokens=250,
                llm_requests=1,
            ),
            provider="gemini",
            model="gemini-3.5-flash-lite",
        )


class _DomainAwareSearchClient:
    def __init__(
        self,
        *,
        official_items: list[dict[str, str]] | None = None,
        linkedin_items: list[dict[str, str]] | None = None,
    ) -> None:
        self._official = official_items or []
        self._linkedin = linkedin_items or []
        self.calls: list[tuple[str, list[str] | None]] = []

    async def search(
        self,
        query: str,
        *,
        max_results: int = 5,
        include_domains: list[str] | None = None,
    ) -> list[dict[str, str]]:
        self.calls.append((query, include_domains))
        if include_domains and include_domains != ["linkedin.com"]:
            return self._official[:max_results]
        return self._linkedin[:max_results]


@pytest.mark.asyncio
async def test_shared_founder_clause_preserves_all_co_founders_without_cross_bleed() -> None:
    """Collective founder clauses assign co-founder role to each named founder safely."""
    pages = [
        CrawledPage(
            url="https://acme.ai/about",
            domain="acme.ai",
            category=PageCategory.ABOUT,
            status_code=200,
            success=True,
            html_content=(
                "<html><body><main>"
                "<p>Acme builds cloud tools. Teams ship faster with Acme.</p>"
                "<p>Co-founders: Alice Wong, Bob Patel, and Carol Lee started Acme.</p>"
                "<figure><img src='/dan.jpg' alt='Dan Kim, CTO at Acme' /></figure>"
                "</main></body></html>"
            ),
        )
    ]
    batch = preprocess_crawled_pages("acme.ai", pages, max_input_tokens=4000)
    llm = _StubLLM(
        {
            "company_name": "Acme",
            "company_overview": "Acme builds cloud tools. Teams ship faster with Acme.",
            "target_audience_icp": "Developers",
            "contact_emails": [],
            "leadership": [
                {"name": "Alice Wong", "role": "Co-founder", "linkedin_url": None},
                {"name": "Bob Patel", "role": "Co-founder", "linkedin_url": None},
                {"name": "Carol Lee", "role": "Co-founder", "linkedin_url": None},
                {"name": "Dan Kim", "role": "CTO", "linkedin_url": None},
            ],
            "source_urls": ["https://acme.ai/about"],
        }
    )
    outcome = await extract_intelligence_from_batch(batch, llm)
    leaders = {m.name: m.role for m in outcome.intelligence.leadership}
    assert leaders["Alice Wong"] == "Co-founder"
    assert leaders["Bob Patel"] == "Co-founder"
    assert leaders["Carol Lee"] == "Co-founder"
    assert leaders["Dan Kim"] == "CTO"


@pytest.mark.asyncio
async def test_official_domain_search_discovers_founders_and_rejects_customers() -> None:
    """Official-domain Tavily search finds founders from blogs and rejects customers."""
    intel = CompanyIntelligence(
        company_name="Acme",
        domain="acme.ai",
        leadership=[],
        leadership_availability=FieldAvailability.CONFIRMED_EMPTY,
    )
    search = _DomainAwareSearchClient(
        official_items=[
            {
                "url": "https://acme.ai/customers/mega-corp",
                "title": "MegaCorp Case Study | Acme",
                "content": "Jane Customer, CEO at MegaCorp loves Acme.",
            },
            {
                "url": "https://acme.ai/blog/seed-round",
                "title": "Announcing Acme Seed Round",
                "content": (
                    "Acme was started by Alice Wong, Co-Founder & CEO, and "
                    "Bob Patel, Co-Founder & CTO. Backed by Investor Ivan, Angel Investor."
                ),
            },
        ]
    )
    res = await discover_leadership_via_tavily(intel, search, max_searches=2)
    assert res.search_requests == 1
    assert search.calls[0][1] == ["acme.ai"]
    names_roles = {m.name: m.role for m in res.intelligence.leadership}
    assert "Alice Wong" in names_roles
    assert "Bob Patel" in names_roles
    assert "Jane Customer" not in names_roles
    assert "Investor Ivan" not in names_roles


@pytest.mark.asyncio
async def test_linkedin_enrichment_recovers_missing_role_from_verified_title() -> None:
    """When role is None, enrich_missing_linkedin_profiles fills verified target-company role."""
    intel = CompanyIntelligence(
        company_name="Acme",
        domain="acme.ai",
        leadership=[LeadershipMember(name="Bob Patel", role=None, linkedin_url=None)],
        leadership_availability=FieldAvailability.AVAILABLE,
    )
    search = _DomainAwareSearchClient(
        linkedin_items=[
            {
                "url": "https://www.linkedin.com/in/bobpatel",
                "title": "Bob Patel - Co-founder and CTO at Acme | LinkedIn",
                "content": "Co-founder and CTO at Acme.",
            }
        ]
    )
    res = await enrich_missing_linkedin_profiles(intel, search, max_searches=2)
    assert res.profiles_enriched == 1
    assert str(res.intelligence.leadership[0].linkedin_url) == "https://www.linkedin.com/in/bobpatel"
    assert res.intelligence.leadership[0].role == "Co-founder and CTO at Acme"


def test_fresh_db_cli_import_json_preserves_provenance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """CLI --import-json loads genuine ResearchJob JSON into a fresh SQLite DB."""
    db_path = tmp_path / "fresh.db"
    json_path = tmp_path / "sample.json"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path}")

    from backend.app.core.config import get_settings

    get_settings.cache_clear()

    job = ResearchJob(
        job_id="import-test-1",
        status="completed",
        domains=["acme.ai"],
        results=[
            ResearchResult(
                domain="acme.ai",
                status="completed",
                intelligence=CompanyIntelligence(
                    company_name="Acme",
                    domain="acme.ai",
                    company_overview="Acme builds cloud tools. Teams ship faster.",
                    target_audience_icp="Developers",
                    confidence_score=0.72,
                    extraction_status="complete",
                ),
                token_usage=TokenUsage(
                    provider="gemini",
                    model="gemini-3.5-flash-lite",
                    prompt_tokens=100,
                    completion_tokens=20,
                    total_tokens=120,
                    llm_requests=1,
                    estimated_cost_usd=0.00008,
                ),
            )
        ],
    )
    json_path.write_text(job.model_dump_json(), encoding="utf-8")

    rc = cli_main(["--import-json", str(json_path)])
    assert rc == 0
    assert cli_main(["--import-json", str(json_path)]) == 1
    json_path.write_text("invalid", encoding="utf-8")
    assert cli_main(["--import-json", str(json_path)]) == 1

    engine = init_db(f"sqlite:///{db_path}")
    try:
        repo = ResearchRepository(engine)
        stored = repo.get_job("import-test-1")
        assert stored is not None
        recs = repo.get_job_results("import-test-1")
        assert len(recs) == 1
        assert recs[0].company_name == "Acme"
        assert "Imported from saved JSON archive" in (recs[0].warnings_json or "")
    finally:
        engine.dispose()


def test_collective_title_does_not_spread_to_other_people() -> None:
    from backend.app.intelligence.extractor import _shared_founder_context_for_clause

    line = "alice wong, founder, interviewed bob patel and dan kim."
    assert _shared_founder_context_for_clause(line, "bob patel", {"alice wong", "dan kim"}) is None


def test_event_page_excludes_other_companies_and_unaffiliated_speakers() -> None:
    from backend.app.intelligence.tavily_search import _extract_official_domain_leaders

    items = [{
        "url": "https://events.acme.ai/summit",
        "title": "Acme summit",
        "content": (
            "Alice Wong, CEO, Acme. Bob Patel, CEO at OtherCo. "
            "Dan Kim, CTO. Carol Lee Founder & CEO @ Acme."
        ),
    }]
    result = _extract_official_domain_leaders(items, company_name="Acme", domain="acme.ai")
    assert {member.name for member, _, _ in result} == {"Alice Wong", "Carol Lee"}
