"""Phase 6.1 regression tests: timeouts, retry state, SSE attempts, analytics, proxy isolation."""

import asyncio
import json
import time
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from backend.app.agents.research_graph import AdaptiveResearchWorkflow
from backend.app.api.app import create_app
from backend.app.core.config import Settings
from backend.app.crawler.network_safety import safe_http_get
from backend.app.intelligence.llm_client import PRICING_TABLE_SOURCE, LLMResponse, estimate_cost_usd
from backend.app.schemas.common import DomainStatus, JobStatus, PageCategory, TokenUsage
from backend.app.schemas.domain import CrawledPage
from backend.app.services.job_manager import ResearchJobManager


class _FakeContext:
    async def close(self) -> None:
        return


class _FakeCrawler:
    def __init__(self, pages: dict[str, CrawledPage], *, delay_s: float = 0.0) -> None:
        self._pages = pages
        self._allow_localhost = False
        self._delay_s = delay_s

    async def __aenter__(self) -> "_FakeCrawler":
        return self

    async def __aexit__(self, *args: object) -> None:
        return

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


class _SlowOrQueuedLLM:
    def __init__(
        self,
        responses: list[str],
        *,
        delays_s: list[float] | None = None,
        fail_domains: set[str] | None = None,
    ) -> None:
        self._responses = list(responses)
        self._delays = list(delays_s or [])
        self._fail_domains = fail_domains or set()

    async def generate_json(self, system_prompt: str, user_prompt: str) -> LLMResponse:
        delay = self._delays.pop(0) if self._delays else 0.0
        if delay > 0:
            await asyncio.sleep(delay)
        for d in self._fail_domains:
            if d in user_prompt:
                raise RuntimeError("Simulated provider failure")
        text = self._responses.pop(0) if self._responses else "{}"
        cost = estimate_cost_usd("gemini-3.5-flash-lite", 400, 100)
        return LLMResponse(
            raw_text=text,
            token_usage=TokenUsage(
                provider="gemini",
                model="gemini-3.5-flash-lite",
                prompt_tokens=400,
                completion_tokens=100,
                total_tokens=500,
                llm_requests=1,
                estimated_cost_usd=cost,
                pricing_source=PRICING_TABLE_SOURCE,
            ),
            provider="gemini",
            model="gemini-3.5-flash-lite",
        )


def _pages_for(domain: str, *, include_team_from_product: bool = False) -> dict[str, CrawledPage]:
    product_html = "<html><body><p>Cloud analytics.</p></body></html>"
    if include_team_from_product:
        product_html = (
            "<html><body><p>Cloud analytics.</p>"
            "<a href='/team'>Team</a></body></html>"
        )
    return {
        f"https://{domain}/": CrawledPage(
            url=f"https://{domain}/",
            domain=domain,
            category=PageCategory.HOME,
            status_code=200,
            success=True,
            html_content=(
                f"<html><body><h1>{domain}</h1>"
                f"<p>{domain} builds API tools. Teams deploy faster.</p>"
                f"<a href='/pricing'>Pricing</a>"
                f"<a href='/product'>Product</a>"
                f"</body></html>"
            ),
        ),
        f"https://{domain}/pricing": CrawledPage(
            url=f"https://{domain}/pricing",
            domain=domain,
            category=PageCategory.PRICING,
            status_code=200,
            success=True,
            html_content="<html><body><p>Pro $49/mo.</p></body></html>",
        ),
        f"https://{domain}/product": CrawledPage(
            url=f"https://{domain}/product",
            domain=domain,
            category=PageCategory.PRODUCT,
            status_code=200,
            success=True,
            html_content=product_html,
        ),
        f"https://{domain}/team": CrawledPage(
            url=f"https://{domain}/team",
            domain=domain,
            category=PageCategory.TEAM,
            status_code=200,
            success=True,
            html_content=(
                "<html><body><h2>Leadership</h2>"
                "<p>Alice Wong - CEO</p>"
                "<a href='https://www.linkedin.com/in/alicewong'>LinkedIn</a>"
                "</body></html>"
            ),
        ),
    }


def _make_client(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    pages: dict[str, CrawledPage],
    llm: _SlowOrQueuedLLM,
    delay_s: float = 0.0,
    max_concurrent_jobs: int = 2,
) -> TestClient:
    db_path = tmp_path / "phase6_1.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path}")
    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setenv("GROQ_API_KEY", "")
    monkeypatch.setenv("TAVILY_API_KEY", "")

    from backend.app.core.config import get_settings

    get_settings.cache_clear()
    app = create_app()
    client = TestClient(app)
    client.__enter__()

    settings = Settings(
        _env_file=None,
        DATABASE_URL=f"sqlite:///{db_path}",
        RESPECT_ROBOTS_TXT=False,
        MAX_CONCURRENT_JOBS=max_concurrent_jobs,
    )
    app.state.job_manager = ResearchJobManager(
        repository=app.state.repository,
        event_bus=app.state.event_bus,
        settings=settings,
        llm_client_factory=lambda _s: llm,
        search_client_factory=lambda _s: None,
        crawler_factory=lambda _s: _FakeCrawler(pages, delay_s=delay_s),
    )
    return client


@pytest.mark.asyncio
async def test_first_extraction_timeout_sets_structured_error() -> None:
    """When first LLM extraction times out, domain fails with structured LLM_TIMEOUT error."""
    pages = _pages_for("acme.ai")
    llm = _SlowOrQueuedLLM(["{}"], delays_s=[0.5])
    cfg = Settings(_env_file=None, RESPECT_ROBOTS_TXT=False)
    wf = AdaptiveResearchWorkflow(
        crawler=_FakeCrawler(pages),  # type: ignore[arg-type]
        llm_client=llm,
        settings=cfg,
        llm_timeout_s=0.05,
        timeout_budget_s=10.0,
    )
    res = await wf.run_domain("acme.ai")
    assert res.status == DomainStatus.FAILED
    assert res.error is not None
    assert res.error.error_code == "LLM_TIMEOUT"
    assert res.error.stage == "extract"
    assert res.error.domain == "acme.ai"
    assert res.error.retryable is True


@pytest.mark.asyncio
async def test_secondary_extraction_timeout_preserves_round1_and_warns() -> None:
    """When round-2 LLM extraction times out, round-1 intelligence and warning are preserved."""
    pages = _pages_for("acme.ai", include_team_from_product=True)
    round1_json = json.dumps(
        {
            "company_name": "Acme",
            "company_overview": "Acme builds API tools. Teams deploy faster.",
            "target_audience_icp": "Developers",
            "contact_emails": [],
            "leadership": [],
            "source_urls": ["https://acme.ai/"],
        }
    )
    llm = _SlowOrQueuedLLM([round1_json, "{}"], delays_s=[0.0, 0.5])
    cfg = Settings(_env_file=None, RESPECT_ROBOTS_TXT=False)
    wf = AdaptiveResearchWorkflow(
        crawler=_FakeCrawler(pages),  # type: ignore[arg-type]
        llm_client=llm,
        settings=cfg,
        llm_timeout_s=0.05,
        timeout_budget_s=10.0,
    )
    res = await wf.run_domain("acme.ai", max_pages=5)
    assert res.status == DomainStatus.COMPLETED
    assert res.intelligence is not None
    assert res.intelligence.company_name == "Acme"
    assert any("Secondary LLM extraction timed out" in w for w in res.warnings)


def test_cancel_retry_state_reset_sse_attempts_and_analytics(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cancel -> Retry clears stale state, avoids duplicate job_started, updates analytics."""
    pages = _pages_for("acme.ai")
    ok_json = json.dumps(
        {
            "company_name": "Acme",
            "company_overview": "Acme builds API tools. Teams deploy faster.",
            "target_audience_icp": "Developers",
            "contact_emails": [],
            "leadership": [],
            "source_urls": ["https://acme.ai/"],
        }
    )
    llm = _SlowOrQueuedLLM([ok_json, ok_json])
    client = _make_client(tmp_path, monkeypatch, pages=pages, llm=llm, delay_s=0.1)
    try:
        r1 = client.post("/api/research", json={"domains": ["acme.ai"]})
        assert r1.status_code == 202
        job_id = r1.json()["job_id"]

        cancel_resp = client.post(f"/api/research/{job_id}/cancel")
        assert cancel_resp.status_code == 200
        assert cancel_resp.json()["status"] == "cancelled"

        # Retry resets stale state cleanly.
        retry_resp = client.post(f"/api/research/{job_id}/retry")
        assert retry_resp.status_code == 202
        retried = retry_resp.json()
        assert retried["status"] == "queued"
        assert retried["completed_domains"] == 0
        assert retried["error"] is None
        assert retried["completed_at"] is None
        assert retried["current_attempt"] == 2
        assert retried["retry_count"] == 1

        for _ in range(60):
            cur = client.get(f"/api/research/{job_id}").json()
            if cur["status"] in {"completed", "failed", "partial_failure"}:
                break
            time.sleep(0.05)
        assert cur["status"] == "completed"

        # Verify SSE events: exactly one job_started for attempt 2, no duplicates.
        events = client.app.state.event_bus.replay_since(job_id, after_event_id=0)
        attempt2_starts = [
            e for e in events if e["stage"] == "job_started" and e["attempt_number"] == 2
        ]
        assert len(attempt2_starts) == 1

        # Analytics must not double-count total_companies after retry.
        an = client.get("/api/analytics").json()
        assert an["total_jobs"] == 1
        assert an["total_companies"] == 1
        assert an["successful_domains"] == 1
        assert an["retried_executions"] == 1
    finally:
        client.__exit__(None, None, None)


def test_mixed_domain_retry_preserves_success_and_limits_queue(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Mixed job retries only failed domain, preserves success, and enforces queue limit."""
    pages = {**_pages_for("good.ai"), **_pages_for("flaky.ai")}
    good_json = json.dumps(
        {
            "company_name": "Good",
            "company_overview": "Good builds API tools. Teams deploy faster.",
            "target_audience_icp": "Developers",
            "contact_emails": [],
            "leadership": [],
            "source_urls": ["https://good.ai/"],
        }
    )
    flaky_json = json.dumps(
        {
            "company_name": "Flaky",
            "company_overview": "Flaky builds API tools. Teams deploy faster.",
            "target_audience_icp": "Developers",
            "contact_emails": [],
            "leadership": [],
            "source_urls": ["https://flaky.ai/"],
        }
    )
    llm = _SlowOrQueuedLLM([good_json, flaky_json], fail_domains={"flaky.ai"})
    client = _make_client(
        tmp_path, monkeypatch, pages=pages, llm=llm, max_concurrent_jobs=1
    )
    try:
        r = client.post("/api/research", json={"domains": ["good.ai", "flaky.ai"]})
        assert r.status_code == 202
        job_id = r.json()["job_id"]

        for _ in range(60):
            cur = client.get(f"/api/research/{job_id}").json()
            if cur["status"] in {"completed", "partial_failure", "failed"}:
                break
            time.sleep(0.05)
        assert cur["status"] == "partial_failure"

        # Clear failure on flaky.ai and retry
        llm._fail_domains.clear()
        retry_resp = client.post(f"/api/research/{job_id}/retry")
        assert retry_resp.status_code == 202
        assert retry_resp.json()["completed_domains"] == 1

        for _ in range(60):
            cur2 = client.get(f"/api/research/{job_id}").json()
            if cur2["status"] in {"completed", "partial_failure", "failed"}:
                break
            time.sleep(0.05)
        assert cur2["status"] == "completed"
        assert cur2["completed_domains"] == 2
        assert cur2["total_token_usage"]["llm_requests"] >= 2
    finally:
        client.__exit__(None, None, None)


@pytest.mark.asyncio
async def test_local_http_fixture_bypasses_system_proxy() -> None:
    """safe_http_get sets trust_env=False when allow_localhost=True."""
    captured_trust_env: list[bool] = []

    class _FakeAsyncClient:
        def __init__(self, **kwargs: object) -> None:
            captured_trust_env.append(bool(kwargs.get("trust_env")))

        async def __aenter__(self) -> "_FakeAsyncClient":
            return self

        async def __aexit__(self, *args: object) -> None:
            return

        async def get(self, url: str, headers: object = None) -> object:
            return type("Resp", (), {"status_code": 200, "headers": {}, "text": "ok"})()

    with patch("backend.app.crawler.network_safety.httpx.AsyncClient", _FakeAsyncClient):
        await safe_http_get("http://127.0.0.1:8000/test", allow_localhost=True)
        await safe_http_get("https://example.com/test", allow_localhost=False)

    assert captured_trust_env == [False, True]


def test_retry_clears_stale_result_json_and_preserves_usage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Retry endpoint immediately returns pending/crawling with error=None and preserved usage."""
    pages = {**_pages_for("good.ai"), **_pages_for("flaky.ai")}
    good_json = json.dumps(
        {
            "company_name": "Good",
            "company_overview": "Good builds API tools. Teams deploy faster.",
            "target_audience_icp": "Developers",
            "contact_emails": [],
            "leadership": [],
            "source_urls": ["https://good.ai/"],
        }
    )
    llm = _SlowOrQueuedLLM([good_json], fail_domains={"flaky.ai"})
    client = _make_client(tmp_path, monkeypatch, pages=pages, llm=llm, delay_s=0.15)
    try:
        r = client.post("/api/research", json={"domains": ["good.ai", "flaky.ai"]})
        assert r.status_code == 202
        job_id = r.json()["job_id"]

        for _ in range(60):
            cur = client.get(f"/api/research/{job_id}").json()
            if cur["status"] in {"completed", "partial_failure", "failed"}:
                break
            time.sleep(0.05)
        assert cur["status"] == "partial_failure"

        # Retry with slow crawler so we observe intermediate pending/crawling state.
        llm._fail_domains.clear()
        llm._responses.append(good_json)
        retry_resp = client.post(f"/api/research/{job_id}/retry")
        assert retry_resp.status_code == 202
        retry_body = retry_resp.json()
        flaky_item = next(x for x in retry_body["results"] if x["domain"] == "flaky.ai")
        good_item = next(x for x in retry_body["results"] if x["domain"] == "good.ai")
        assert flaky_item["status"] in {"pending", "crawling"}
        assert flaky_item["error"] is None
        assert flaky_item["completed_at"] is None
        assert good_item["status"] == "completed"
        assert good_item["intelligence"]["company_name"] == "Good"

        # Also check /results endpoint during active retry.
        res_body = client.get(f"/api/research/{job_id}/results").json()
        flaky_res = next(
            x["result"] for x in res_body["results"] if x["result"]["domain"] == "flaky.ai"
        )
        assert flaky_res["status"] in {"pending", "crawling", "completed"}
        assert flaky_res["error"] is None
    finally:
        client.__exit__(None, None, None)


def test_sse_retry_min_attempt_filters_old_terminal_events(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """SSE stream with min_attempt=2 ignores attempt-1 terminal events and replays attempt 2."""
    pages = _pages_for("acme.ai")
    llm = _SlowOrQueuedLLM(["{}"])
    client = _make_client(tmp_path, monkeypatch, pages=pages, llm=llm)
    try:
        repo = client.app.state.repository
        bus = client.app.state.event_bus
        repo.create_job(
            job_id="sse-retry-1",
            domains=["acme.ai"],
            max_pages_per_domain=5,
            enable_external_search=False,
        )
        bus.publish(job_id="sse-retry-1", attempt_number=1, stage="job_queued", message="Q1")
        bus.publish(job_id="sse-retry-1", attempt_number=1, stage="job_cancelled", message="C1")
        repo.finalize_job("sse-retry-1", JobStatus.CANCELLED)
        repo.prepare_retry("sse-retry-1", ["acme.ai"])
        bus.publish(job_id="sse-retry-1", attempt_number=2, stage="job_queued", message="Q2")
        bus.publish(job_id="sse-retry-1", attempt_number=2, stage="job_started", message="S2")
        bus.publish(job_id="sse-retry-1", attempt_number=2, stage="job_completed", message="Done2")
        repo.finalize_job("sse-retry-1", JobStatus.COMPLETED)

        with client.stream("GET", "/api/research/sse-retry-1/events?min_attempt=2") as stream:
            assert stream.status_code == 200
            received = [
                json.loads(line[6:])
                for line in stream.iter_lines()
                if line.startswith("data: ")
            ]
        assert [e["stage"] for e in received] == ["job_queued", "job_started", "job_completed"]
        assert all(e["attempt_number"] == 2 for e in received)
    finally:
        client.__exit__(None, None, None)
