"""Phase 6 tests: SSE ordering, replay, multi-subscriber, LLM retry budget, confidence."""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from backend.app.core.exceptions import IntelligenceExtractionError
from backend.app.database.repository import ResearchRepository
from backend.app.database.session import init_db
from backend.app.intelligence.confidence import compute_confidence_score
from backend.app.intelligence.llm_client import GeminiLLMClient, LLMRequestBudget
from backend.app.processing.pipeline import PreprocessingBatchResult
from backend.app.schemas.common import FieldAvailability, PageCategory, SourceEvidence
from backend.app.schemas.domain import CleanedDocument
from backend.app.schemas.intelligence import (
    CompanyIntelligence,
    ContactInformation,
    LeadershipMember,
)
from backend.app.services.event_bus import EventBus


def test_sse_event_bus_ordering_replay_and_multi_subscriber(tmp_path: Path) -> None:
    """EventBus persists monotonic event_ids, replays since Last-Event-ID, and fans out."""
    engine = init_db(f"sqlite:///{tmp_path / 'sse.db'}")
    repo = ResearchRepository(engine)
    repo.create_job(
        job_id="job-sse-1",
        domains=["acme.ai"],
        max_pages_per_domain=5,
        enable_external_search=False,
    )
    bus = EventBus(repo)
    q1 = bus.subscribe("job-sse-1")
    q2 = bus.subscribe("job-sse-1")

    e1 = bus.publish(job_id="job-sse-1", stage="job_queued", message="Queued")
    e2 = bus.publish(job_id="job-sse-1", domain="acme.ai", stage="domain_started", message="Start")
    e3 = bus.publish(job_id="job-sse-1", stage="job_completed", message="Done")

    assert e1["event_id"] < e2["event_id"] < e3["event_id"]
    assert q1.qsize() == 3
    assert q2.qsize() == 3

    # Disconnect q1 without affecting q2 or persisted replay.
    bus.unsubscribe("job-sse-1", q1)
    replayed = bus.replay_since("job-sse-1", after_event_id=e1["event_id"])
    assert [ev["event_id"] for ev in replayed] == [e2["event_id"], e3["event_id"]]
    engine.dispose()


@pytest.mark.asyncio
async def test_provider_retries_respect_shared_llm_request_budget() -> None:
    """With max_requests=1 and simulated 503, provider is called at most once."""
    calls = 0

    def _failing_generate(*args: object, **kwargs: object) -> object:
        nonlocal calls
        calls += 1
        raise RuntimeError("503 Service Unavailable")

    budget = LLMRequestBudget(max_requests=1)
    client = GeminiLLMClient(api_key="test-key", model="gemini-3.5-flash-lite", max_retries=3)

    fake_types = SimpleNamespace(GenerateContentConfig=lambda **kw: kw)
    fake_genai = SimpleNamespace(
        types=fake_types,
        Client=lambda api_key: SimpleNamespace(
            models=SimpleNamespace(generate_content=_failing_generate)
        ),
    )
    with (
        patch.dict(
            "sys.modules",
            {
                "google": SimpleNamespace(genai=fake_genai),
                "google.genai": fake_genai,
                "google.genai.types": fake_types,
            },
        ),
        pytest.raises(IntelligenceExtractionError) as exc_info,
    ):
        await client.generate_json("sys", "usr", budget=budget)

    assert calls == 1
    assert budget.used_requests == 1
    assert exc_info.value.error_code == "LLM_BUDGET_EXCEEDED"


def test_confidence_calibration_penalizes_missing_roles_and_linkedin() -> None:
    """Partial leadership role/LinkedIn coverage cannot score 1.0; full coverage scores higher."""
    batch = PreprocessingBatchResult(
        domain="example.com",
        documents=[
            CleanedDocument(
                url="https://example.com/",
                domain="example.com",
                category=PageCategory.HOME,
                title="Home",
                cleaned_text="Example builds API tools. Teams use Example.",
                char_count=600,
                approx_tokens=120,
            ),
            CleanedDocument(
                url="https://example.com/about",
                domain="example.com",
                category=PageCategory.ABOUT,
                title="About",
                cleaned_text="Leadership team.",
                char_count=200,
                approx_tokens=40,
            ),
            CleanedDocument(
                url="https://example.com/contact",
                domain="example.com",
                category=PageCategory.CONTACT,
                title="Contact",
                cleaned_text="info@example.com",
                char_count=100,
                approx_tokens=20,
            ),
            CleanedDocument(
                url="https://example.com/team",
                domain="example.com",
                category=PageCategory.TEAM,
                title="Team",
                cleaned_text="Founders",
                char_count=100,
                approx_tokens=20,
            ),
        ],
        cleaned_chars=1000,
    )
    sources = [
        SourceEvidence(
            url="https://example.com/",
            page_category=PageCategory.HOME,
            field_name="overview",
        ),
        SourceEvidence(
            url="https://example.com/about",
            page_category=PageCategory.ABOUT,
            field_name="leadership",
        ),
        SourceEvidence(
            url="https://example.com/contact",
            page_category=PageCategory.CONTACT,
            field_name="emails",
        ),
        SourceEvidence(
            url="https://example.com/team",
            page_category=PageCategory.TEAM,
            field_name="leadership",
        ),
    ]
    partial_intel = CompanyIntelligence(
        company_name="Example",
        domain="example.com",
        company_overview="Example builds API tools. Teams use Example.",
        target_audience_icp="Developers",
        contact_info=ContactInformation(
            emails=["info@example.com"],
            emails_availability=FieldAvailability.AVAILABLE,
        ),
        leadership=[
            LeadershipMember(
                name="Alice Wong",
                role="CEO",
                linkedin_url="https://www.linkedin.com/in/alicewong",
            ),
            LeadershipMember(
                name="Bob Patel",
                role=None,
                linkedin_url="https://www.linkedin.com/in/bobpatel",
            ),
            LeadershipMember(name="Cara Lee", role=None, linkedin_url=None),
        ],
        leadership_availability=FieldAvailability.AVAILABLE,
        extraction_status="complete",
        sources=sources,
    )
    full_intel = partial_intel.model_copy(
        update={
            "leadership": [
                LeadershipMember(
                    name="Alice Wong",
                    role="CEO",
                    linkedin_url="https://www.linkedin.com/in/alicewong",
                ),
                LeadershipMember(
                    name="Bob Patel",
                    role="CTO",
                    linkedin_url="https://www.linkedin.com/in/bobpatel",
                ),
            ]
        }
    )

    partial_score = compute_confidence_score(partial_intel, batch)
    full_score = compute_confidence_score(full_intel, batch)
    assert partial_score.total < 0.95
    assert full_score.total > partial_score.total
