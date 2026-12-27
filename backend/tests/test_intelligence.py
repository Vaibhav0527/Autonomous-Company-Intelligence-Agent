"""Unit tests for Phase 4 LLM extraction, grounding, confidence scoring, and error handling."""

import json
from pathlib import Path

import pytest

from backend.app.cli import main as cli_main
from backend.app.core.config import Settings, clear_settings_cache
from backend.app.core.exceptions import ConfigurationError, IntelligenceExtractionError
from backend.app.crawler.playwright_crawler import DomainCrawlResult
from backend.app.intelligence.extractor import extract_intelligence_from_batch
from backend.app.intelligence.llm_client import (
    GeminiLLMClient,
    GroqLLMClient,
    LLMResponse,
    create_llm_client,
    estimate_cost_usd,
)
from backend.app.intelligence.service import extract_domain_from_crawl
from backend.app.processing.pipeline import preprocess_crawled_pages
from backend.app.schemas.common import (
    DomainStatus,
    FieldAvailability,
    PageCategory,
    StructuredError,
    TokenUsage,
)
from backend.app.schemas.domain import CrawledPage


class _StubLLMClient:
    """Deterministic stub LLM client returning queued responses."""

    def __init__(self, responses: list[str]) -> None:
        self._responses = list(responses)
        self.calls: list[tuple[str, str]] = []

    async def generate_json(self, system_prompt: str, user_prompt: str) -> LLMResponse:
        self.calls.append((system_prompt, user_prompt))
        text = self._responses.pop(0) if self._responses else "{}"
        return LLMResponse(
            raw_text=text,
            token_usage=TokenUsage(
                provider="gemini",
                model="gemini-2.5-flash",
                prompt_tokens=100,
                completion_tokens=50,
                total_tokens=150,
                estimated_cost_usd=estimate_cost_usd("gemini-2.5-flash", 100, 50),
            ),
            provider="gemini",
            model="gemini-2.5-flash",
        )


def _sample_batch():
    html = """
    <html><body><main>
      <h1>About Acme</h1>
      <p>Acme builds cloud observability tools for engineering teams.
      Enterprises use Acme to debug distributed microservices in real time.</p>
      <p>Target customers are B2B SaaS DevOps and SRE teams.</p>
      <p>Contact us at hello@acme.ai for enterprise inquiries.</p>
      <div class="leader-card">
        <span>Jane Doe — Co-Founder &amp; CEO</span>
        <a href="https://www.linkedin.com/in/janedoe">LinkedIn</a>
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


def test_create_llm_client_handles_missing_credentials_and_providers() -> None:
    """Missing keys must raise ConfigurationError; configured keys return right client."""
    with pytest.raises(ConfigurationError):
        create_llm_client(Settings(_env_file=None, LLM_PROVIDER="gemini", GEMINI_API_KEY=None))

    with pytest.raises(ConfigurationError):
        create_llm_client(Settings(_env_file=None, LLM_PROVIDER="groq", GROQ_API_KEY=None))

    gem = create_llm_client(
        Settings(_env_file=None, LLM_PROVIDER="gemini", GEMINI_API_KEY="AIzaTestKey1234567890")
    )
    assert isinstance(gem, GeminiLLMClient)

    groq_client = create_llm_client(
        Settings(_env_file=None, LLM_PROVIDER="groq", GROQ_API_KEY="gsk_TestKey1234567890")
    )
    assert isinstance(groq_client, GroqLLMClient)


@pytest.mark.asyncio
async def test_extractor_retries_malformed_json_and_sums_tokens() -> None:
    """Malformed JSON should trigger bounded retry and aggregate token usage."""
    batch = _sample_batch()
    valid_json = json.dumps(
        {
            "company_name": "Acme",
            "company_overview": (
                "Acme builds cloud observability tools for engineering teams. "
                "Enterprises use it to debug distributed microservices."
            ),
            "target_audience_icp": "B2B SaaS DevOps and SRE teams",
            "contact_emails": ["hello@acme.ai"],
            "contact_page_url": "https://acme.ai/about",
            "leadership": [
                {
                    "name": "Jane Doe",
                    "role": "Co-Founder & CEO",
                    "linkedin_url": "https://www.linkedin.com/in/janedoe",
                    "source_url": "https://acme.ai/about",
                }
            ],
            "source_urls": ["https://acme.ai/about"],
        }
    )
    client = _StubLLMClient(["not valid json {{{", valid_json])
    outcome = await extract_intelligence_from_batch(batch, client, max_json_retries=2)

    assert outcome.retries_used == 1
    assert outcome.token_usage.total_tokens == 300
    assert outcome.intelligence.extraction_status == "complete"
    assert outcome.intelligence.confidence_score is not None
    assert outcome.intelligence.confidence_score > 0.5


@pytest.mark.asyncio
async def test_extractor_fails_cleanly_on_repeated_malformed_json() -> None:
    """Exhausting JSON retries must raise IntelligenceExtractionError."""
    batch = _sample_batch()
    client = _StubLLMClient(["bad", "still bad", "nope"])
    with pytest.raises(IntelligenceExtractionError):
        await extract_intelligence_from_batch(batch, client, max_json_retries=2)


@pytest.mark.asyncio
async def test_extractor_strips_hallucinated_emails_leaders_and_urls() -> None:
    """Ungrounded emails, fabricated leaders, /company/ LinkedIn, and fake URLs are stripped."""
    batch = _sample_batch()
    hallucinated_json = json.dumps(
        {
            "company_name": "Acme",
            "company_overview": (
                "Acme builds cloud observability tools for engineering teams. "
                "Enterprises use it to debug distributed microservices."
            ),
            "target_audience_icp": "DevOps teams",
            "contact_emails": ["hello@acme.ai", "fake-ceo@acme.ai"],
            "contact_page_url": "https://acme.ai/nonexistent-contact",
            "leadership": [
                {
                    "name": "Jane Doe",
                    "role": "CEO",
                    "linkedin_url": "https://www.linkedin.com/in/hallucinated-jane",
                    "source_url": "https://acme.ai/about",
                },
                {
                    "name": "Completely Fabricated Person",
                    "role": "CTO",
                    "linkedin_url": "https://www.linkedin.com/company/acme",
                    "source_url": "https://acme.ai/fake",
                },
            ],
            "source_urls": ["https://acme.ai/about", "https://acme.ai/invented"],
        }
    )
    client = _StubLLMClient([hallucinated_json])
    outcome = await extract_intelligence_from_batch(batch, client)

    intel = outcome.intelligence
    assert outcome.hallucinations_stripped >= 4
    assert intel.contact_info is not None
    assert [str(e) for e in (intel.contact_info.emails or [])] == ["hello@acme.ai"]
    assert intel.contact_info.contact_page_url is None
    assert intel.leadership is not None
    assert len(intel.leadership) == 1
    assert intel.leadership[0].name == "Jane Doe"
    assert intel.leadership[0].linkedin_url is None


@pytest.mark.asyncio
async def test_extractor_distinguishes_incomplete_and_invalid_two_sentence_overview() -> None:
    """Missing ICP/leadership or invalid sentence count marks extraction_status='incomplete'."""
    no_email_pages = [
        CrawledPage(
            url="https://acme.ai/about",
            domain="acme.ai",
            category=PageCategory.ABOUT,
            status_code=200,
            success=True,
            html_content="<html><body><main><p>Acme builds cloud tools.</p></main></body></html>",
        )
    ]
    batch = preprocess_crawled_pages("acme.ai", no_email_pages, max_input_tokens=4000)
    incomplete_json = json.dumps(
        {
            "company_name": "Acme",
            "company_overview": "Only one sentence.",
            "target_audience_icp": None,
            "contact_emails": [],
            "leadership": None,
            "source_urls": ["https://acme.ai/about"],
        }
    )
    client = _StubLLMClient([incomplete_json, incomplete_json])
    outcome = await extract_intelligence_from_batch(batch, client, max_json_retries=1)

    intel = outcome.intelligence
    assert intel.company_overview is None
    assert intel.extraction_status == "incomplete"
    assert intel.leadership is None
    assert intel.leadership_availability == FieldAvailability.UNAVAILABLE
    assert intel.contact_info is not None
    assert intel.contact_info.emails == []
    assert intel.contact_info.emails_availability == FieldAvailability.CONFIRMED_EMPTY


@pytest.mark.asyncio
async def test_extract_domain_from_crawl_isolates_failed_crawl() -> None:
    """Failed DomainCrawlResult must map to DomainStatus.FAILED without calling LLM."""
    failed_crawl = DomainCrawlResult(
        domain="unreachable.example",
        homepage_success=False,
        error=StructuredError(
            error_code="HOMEPAGE_CRAWL_FAILED",
            message="Timeout",
            stage="crawl",
            domain="unreachable.example",
        ),
    )
    client = _StubLLMClient([])
    res = await extract_domain_from_crawl(failed_crawl, client)
    assert res.status == DomainStatus.FAILED
    assert res.error is not None
    assert client.calls == []


def test_cli_end_to_end_persists_partial_failure_json(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CLI --domains --output should persist valid ResearchJob JSON even with partial failures."""
    db_file = tmp_path / "e2e.db"
    out_file = tmp_path / "output.json"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaTestKey1234567890")
    clear_settings_cache()

    async def _fake_crawl_domains(self, domains, **kwargs):
        on_done = kwargs.get("on_domain_complete")
        res = DomainCrawlResult(
            domain="acme.ai",
            homepage_success=True,
            crawled_pages=[
                CrawledPage(
                    url="https://acme.ai/about",
                    domain="acme.ai",
                    category=PageCategory.ABOUT,
                    status_code=200,
                    success=True,
                    html_content=(
                        "<html><body><main>"
                        "<p>Acme builds APIs. Developers use Acme daily.</p>"
                        "<p>Target audience: SaaS engineers.</p>"
                        "</main></body></html>"
                    ),
                )
            ],
        )
        if on_done:
            await on_done(res)
        return [res]

    stub_client = _StubLLMClient(
        [
            json.dumps(
                {
                    "company_name": "Acme",
                    "company_overview": (
                        "Acme builds APIs. Developers use Acme daily."
                    ),
                    "target_audience_icp": "SaaS engineers",
                    "contact_emails": [],
                    "leadership": [],
                    "source_urls": ["https://acme.ai/about"],
                }
            )
        ]
    )

    monkeypatch.setattr(
        "backend.app.crawler.playwright_crawler.PlaywrightCrawler.crawl_domains",
        _fake_crawl_domains,
    )
    monkeypatch.setattr("backend.app.cli.create_llm_client", lambda s: stub_client)

    exit_code = cli_main(
        ["--domains", "not_a_domain", "acme.ai", "--output", str(out_file)]
    )
    clear_settings_cache()

    assert exit_code == 0
    assert out_file.exists()
    data = json.loads(out_file.read_text(encoding="utf-8"))
    assert data["status"] == "partial_failure"
    assert len(data["results"]) == 2
    assert data["total_token_usage"]["total_tokens"] == 150
