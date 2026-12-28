"""Phase 6 tests: REST API, SQLite persistence, history, analytics, exports, cancel, retry."""

import asyncio
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app.api.app import create_app
from backend.app.core.config import Settings
from backend.app.database.repository import ResearchRepository
from backend.app.database.session import init_db
from backend.app.intelligence.llm_client import PRICING_TABLE_SOURCE, LLMResponse, estimate_cost_usd
from backend.app.schemas.common import DomainStatus, JobStatus, PageCategory, TokenUsage
from backend.app.schemas.domain import CrawledPage
from backend.app.services.export_service import sanitize_csv_cell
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


class _FakeLLM:
    def __init__(self, payload: dict[str, object]) -> None:
        self._payload = payload

    async def generate_json(self, system_prompt: str, user_prompt: str) -> LLMResponse:
        cost = estimate_cost_usd("gemini-3.5-flash-lite", 500, 100)
        return LLMResponse(
            raw_text=json.dumps(self._payload),
            token_usage=TokenUsage(
                provider="gemini",
                model="gemini-3.5-flash-lite",
                prompt_tokens=500,
                completion_tokens=100,
                total_tokens=600,
                llm_requests=1,
                estimated_cost_usd=cost,
                pricing_source=PRICING_TABLE_SOURCE,
            ),
            provider="gemini",
            model="gemini-3.5-flash-lite",
        )


def _sample_pages(domain: str = "acme.ai") -> dict[str, CrawledPage]:
    return {
        f"https://{domain}/": CrawledPage(
            url=f"https://{domain}/",
            domain=domain,
            category=PageCategory.HOME,
            status_code=200,
            success=True,
            html_content=(
                "<html><body><h1>Acme</h1>"
                "<p>Acme builds developer tools. It serves engineering teams.</p>"
                "<a href='/team'>Team</a><a href='/contact'>Contact</a></body></html>"
            ),
            visible_text="Acme builds developer tools. It serves engineering teams.",
        ),
        f"https://{domain}/team": CrawledPage(
            url=f"https://{domain}/team",
            domain=domain,
            category=PageCategory.TEAM,
            status_code=200,
            success=True,
            html_content=(
                "<html><body><h2>Leadership</h2>"
                "<p>Alice Wong - CEO at Acme</p>"
                "<a href='https://www.linkedin.com/in/alicewong'>LinkedIn</a>"
                "</body></html>"
            ),
            visible_text="Leadership Alice Wong - CEO at Acme",
        ),
        f"https://{domain}/contact": CrawledPage(
            url=f"https://{domain}/contact",
            domain=domain,
            category=PageCategory.CONTACT,
            status_code=200,
            success=True,
            html_content="<html><body><p>Email hello@acme.ai</p></body></html>",
            visible_text="Email hello@acme.ai",
        ),
    }


def _build_test_client(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    pages: dict[str, CrawledPage] | None = None,
    llm_payload: dict[str, object] | None = None,
    delay_s: float = 0.0,
    max_concurrent_jobs: int = 2,
) -> tuple[TestClient, Path]:
    db_path = tmp_path / "test_phase6.db"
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
        llm_client_factory=lambda _s: _FakeLLM(
            llm_payload
            or {
                "company_name": "Acme",
                "company_overview": "Acme builds developer tools. It serves engineering teams.",
                "target_audience_icp": "Engineering teams",
                "contact_emails": ["hello@acme.ai"],
                "leadership": [
                    {
                        "name": "Alice Wong",
                        "role": "CEO",
                        "linkedin_url": "https://www.linkedin.com/in/alicewong",
                    }
                ],
                "source_urls": ["https://acme.ai/", "https://acme.ai/team"],
            }
        ),
        search_client_factory=lambda _s: None,
        crawler_factory=lambda _s: _FakeCrawler(pages or _sample_pages(), delay_s=delay_s),
    )
    return client, db_path


def test_health_config_status_and_no_secret_leakage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Health & config/status expose booleans and limits without any raw credentials."""
    client, _ = _build_test_client(tmp_path, monkeypatch)
    try:
        h = client.get("/api/health")
        assert h.status_code == 200
        assert h.json()["database"] == "connected"
        assert h.json()["llm_configured"] is False

        c = client.get("/api/config/status")
        assert c.status_code == 200
        body = c.json()
        assert body["database"] == "connected"
        assert body["llm_configured"] is False
        assert body["tavily_configured"] is False
        assert "GEMINI_API_KEY" not in json.dumps(body)
        assert body["limits"]["max_agent_steps"] == 15
    finally:
        client.__exit__(None, None, None)


def test_research_lifecycle_history_company_analytics_and_exports(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Full job lifecycle: create, mixed domains, detail, history, analytics, exports."""
    pages = {
        **_sample_pages("acme.ai"),
        # Formula-like overview to verify CSV formula injection protection.
    }
    client, _ = _build_test_client(tmp_path, monkeypatch, pages=pages)
    try:
        # Empty analytics works cleanly.
        empty_an = client.get("/api/analytics")
        assert empty_an.status_code == 200
        assert empty_an.json()["total_jobs"] == 0

        # Invalid job ID -> 404
        assert client.get("/api/research/nonexistent-id").status_code == 404

        # Mixed valid + invalid + duplicate domains -> 202 partial failure
        resp = client.post(
            "/api/research",
            json={
                "domains": ["https://acme.ai/", "acme.ai", "127.0.0.1"],
                "max_pages_per_domain": 5,
                "enable_external_search": False,
            },
        )
        assert resp.status_code == 202
        created = resp.json()
        job_id = created["job_id"]
        assert created["status"] == "queued"
        assert created["total_domains"] == 2

        # Poll until terminal
        import time

        for _ in range(50):
            job = client.get(f"/api/research/{job_id}").json()
            if job["status"] in {"completed", "partial_failure", "failed"}:
                break
            time.sleep(0.05)

        assert job["status"] == "partial_failure"
        assert job["completed_domains"] == 2

        # Results + Company detail
        res_resp = client.get(f"/api/research/{job_id}/results")
        assert res_resp.status_code == 200
        items = res_resp.json()["results"]
        acme_item = next(i for i in items if i["result"]["domain"] == "acme.ai")
        comp_resp = client.get(f"/api/companies/{acme_item['result_id']}")
        assert comp_resp.status_code == 200
        comp = comp_resp.json()
        assert comp["emails"] == ["hello@acme.ai"]
        assert comp["leadership"][0]["name"] == "Alice Wong"

        # History pagination & filtering
        hist = client.get("/api/history?domain=acme.ai&status=partial_failure").json()
        assert hist["total"] == 1
        assert hist["items"][0]["job_id"] == job_id

        # Analytics
        an = client.get("/api/analytics").json()
        assert an["total_jobs"] == 1
        assert an["total_companies"] == 2
        assert an["successful_domains"] == 1
        assert an["failed_domains"] == 1
        assert an["total_tokens"] == 600

        # JSON & CSV exports
        ej = client.get(f"/api/research/{job_id}/export/json")
        assert ej.status_code == 200
        assert "attachment; filename=" in ej.headers["content-disposition"]
        assert json.loads(ej.text)["job_id"] == job_id

        ec = client.get(f"/api/research/{job_id}/export/csv")
        assert ec.status_code == 200
        assert "acme.ai" in ec.text
        assert "127.0.0.1" in ec.text
        assert sanitize_csv_cell("=HYPERLINK(\"http://evil\")").startswith("'")
    finally:
        client.__exit__(None, None, None)


def test_duplicate_active_job_cancellation_and_retry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Duplicate active submissions return 409; cancel preserves state; retry reruns failed only."""
    client, _ = _build_test_client(tmp_path, monkeypatch, delay_s=0.15)
    try:
        r1 = client.post("/api/research", json={"domains": ["acme.ai"]})
        assert r1.status_code == 202
        job_id = r1.json()["job_id"]

        # Duplicate active job -> 409
        r_dup = client.post("/api/research", json={"domains": ["acme.ai"]})
        assert r_dup.status_code == 409

        # Cancel running job
        c_resp = client.post(f"/api/research/{job_id}/cancel")
        assert c_resp.status_code == 200
        assert c_resp.json()["status"] == "cancelled"

        # Retry failed domains on cancelled job
        retry_resp = client.post(f"/api/research/{job_id}/retry")
        assert retry_resp.status_code == 202

        import time

        for _ in range(50):
            job = client.get(f"/api/research/{job_id}").json()
            if job["status"] in {"completed", "failed", "partial_failure"}:
                break
            time.sleep(0.05)
        assert job["status"] == "completed"
    finally:
        client.__exit__(None, None, None)


def test_interrupted_job_recovery_on_restart(tmp_path: Path) -> None:
    """Jobs left queued/running in SQLite are marked interrupted on app startup."""
    db_path = tmp_path / "restart.db"
    engine = init_db(f"sqlite:///{db_path}")
    repo = ResearchRepository(engine)
    repo.create_job(
        job_id="stuck-job-1",
        domains=["acme.ai"],
        max_pages_per_domain=5,
        enable_external_search=False,
    )
    repo.mark_job_running("stuck-job-1")
    engine.dispose()

    # Simulate restart by re-initializing and running recover_interrupted_jobs
    engine2 = init_db(f"sqlite:///{db_path}")
    repo2 = ResearchRepository(engine2)
    recovered = repo2.recover_interrupted_jobs()
    assert recovered == 1
    job = repo2.get_job("stuck-job-1")
    assert job is not None
    assert job.status == JobStatus.INTERRUPTED.value
    results = repo2.get_job_results("stuck-job-1")
    assert results[0].status == DomainStatus.FAILED.value
    engine2.dispose()
