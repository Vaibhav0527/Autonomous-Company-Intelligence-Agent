"""Phase 2.1 regression tests for classification, isolation, output, and redirect/robots safety."""

import asyncio
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from backend.app.cli import main as cli_main
from backend.app.core.config import Settings, clear_settings_cache
from backend.app.crawler.discovery import categorize_url
from backend.app.crawler.network_safety import safe_http_get
from backend.app.crawler.playwright_crawler import (
    DomainCrawlResult,
    HostScheduler,
    PlaywrightCrawler,
)
from backend.app.crawler.robots import fetch_robots_policy
from backend.app.schemas.common import PageCategory


@pytest.mark.parametrize(
    ("url", "expected_category"),
    [
        ("https://example.com/company/contact-sales", PageCategory.CONTACT),
        ("https://example.com/company/careers", PageCategory.CAREERS),
        ("https://example.com/company/press-media", PageCategory.BLOG),
        ("https://example.com/solutions/innovation-teams", PageCategory.PRODUCT),
        ("https://example.com/company/about-postman", PageCategory.ABOUT),
        ("https://example.com/company", PageCategory.ABOUT),
        ("https://example.com/about/team", PageCategory.TEAM),
        ("https://example.com/company/leadership", PageCategory.TEAM),
    ],
)
def test_specificity_aware_page_classification(
    url: str,
    expected_category: PageCategory,
) -> None:
    """Ambiguous nested URLs must classify by leaf specificity, not first substring."""
    category, score = categorize_url(url)
    assert category == expected_category
    assert 0.15 <= score <= 1.0


@pytest.mark.asyncio
async def test_safe_http_get_validates_redirects_before_requesting_and_bounds_loops() -> None:
    """safe_http_get must block unsafe redirects before requesting and bound redirect loops."""
    target_hits: list[str] = []

    class _RedirectHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            return

        def do_GET(self) -> None:  # noqa: N802
            target_hits.append(self.path)
            if self.path == "/to-metadata":
                self.send_response(302)
                self.send_header("Location", "http://169.254.169.254/latest/meta-data/")
                self.end_headers()
            elif self.path == "/loop-a":
                self.send_response(302)
                self.send_header("Location", "/loop-b")
                self.end_headers()
            elif self.path == "/loop-b":
                self.send_response(302)
                self.send_header("Location", "/loop-a")
                self.end_headers()
            else:
                self.send_response(200)
                self.end_headers()

    server = ThreadingHTTPServer(("127.0.0.1", 0), _RedirectHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        with pytest.raises(ValueError, match="Blocked non-public IP"):
            await safe_http_get(
                f"http://127.0.0.1:{port}/to-metadata",
                allow_localhost=True,
                max_redirects=3,
            )

        with pytest.raises(ValueError, match="maximum redirect limit"):
            await safe_http_get(
                f"http://127.0.0.1:{port}/loop-a",
                allow_localhost=True,
                max_redirects=2,
            )
    finally:
        server.shutdown()
        server.server_close()


@pytest.mark.asyncio
async def test_robots_preserves_declared_crawl_delay_without_shortening() -> None:
    """Declared Crawl-delay in robots.txt must not be artificially shortened."""

    class _RobotsHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            return

        def do_GET(self) -> None:  # noqa: N802
            if self.path == "/robots.txt":
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"User-agent: *\nCrawl-delay: 5\nDisallow: /private\n")
            else:
                self.send_response(404)
                self.end_headers()

    server = ThreadingHTTPServer(("127.0.0.1", 0), _RobotsHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        policy = await fetch_robots_policy(f"127.0.0.1:{port}", allow_localhost=True)
        # Note: urlparse/validate uses hostname; direct localhost port works for httpx test
        assert policy.found is True
        assert policy.crawl_delay == 5.0
        assert policy.can_fetch(f"http://127.0.0.1:{port}/about") is True
        assert policy.can_fetch(f"http://127.0.0.1:{port}/private/secret") is False
    finally:
        server.shutdown()
        server.server_close()


@pytest.mark.asyncio
async def test_host_scheduler_spaces_concurrent_requests() -> None:
    """Concurrent tasks targeting the same host must be paced by crawl_delay."""
    scheduler = HostScheduler(delay_seconds=0.15)
    timestamps: list[float] = []

    async def _worker() -> None:
        await scheduler.wait_turn("https://example.com/page")
        timestamps.append(time.monotonic())

    await asyncio.gather(_worker(), _worker(), _worker())
    timestamps.sort()
    assert timestamps[1] - timestamps[0] >= 0.12
    assert timestamps[2] - timestamps[1] >= 0.12


@pytest.mark.asyncio
async def test_crawl_domains_isolates_invalid_and_cleanup_failures(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Invalid domains or cleanup errors must not terminate sibling domain crawls."""
    settings = Settings(_env_file=None, MAX_CONCURRENT_DOMAINS=2, RESPECT_ROBOTS_TXT=False)
    async with PlaywrightCrawler(settings) as crawler:
        async def _fake_crawl_domain(raw_domain: str, **kwargs: object) -> DomainCrawlResult:
            if raw_domain == "boom.example":
                raise RuntimeError("Simulated unexpected crash")
            if raw_domain == "bad_domain":
                from backend.app.utils.domain import validate_domain

                validate_domain(raw_domain)
            return DomainCrawlResult(domain=raw_domain, homepage_success=True, elapsed_ms=10)

        monkeypatch.setattr(crawler, "crawl_domain", _fake_crawl_domain)
        results = await crawler.crawl_domains(["bad_domain", "boom.example", "good.com"])

    assert len(results) == 3
    assert results[0].homepage_success is False
    assert results[0].error is not None
    assert results[1].homepage_success is False
    assert results[1].error is not None
    assert results[2].domain == "good.com"
    assert results[2].homepage_success is True


def test_cli_crawl_only_isolates_invalid_domains_and_persists_output(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CLI --crawl-only should continue valid domains when an invalid domain is present."""
    db_file = tmp_path / "cli_iso.db"
    out_file = tmp_path / "crawl_results.json"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    clear_settings_cache()

    async def _fake_run_crawl_only(
        valid_domains: list[str],
        invalid_results: list[DomainCrawlResult],
        *,
        output_path: Path,
        max_pages: int | None,
        max_depth: int | None,
    ) -> list[DomainCrawlResult]:
        res = list(invalid_results)
        for d in valid_domains:
            res.append(DomainCrawlResult(domain=d, homepage_success=True, elapsed_ms=42))
        return res

    monkeypatch.setattr("backend.app.cli._run_crawl_only", _fake_run_crawl_only)

    exit_code = cli_main(
        [
            "--crawl-only",
            "--domains",
            "not_a_domain",
            "postman.com",
            "--output",
            str(out_file),
        ]
    )
    clear_settings_cache()

    assert exit_code == 0
    assert out_file.exists()
    data = json.loads(out_file.read_text(encoding="utf-8"))
    assert data["total_domains"] == 2
    domains_by_name = {d["domain"]: d for d in data["domains"]}
    assert domains_by_name["not_a_domain"]["error"]["error_code"] == "DOMAIN_VALIDATION_ERROR"
    assert domains_by_name["postman.com"]["homepage_success"] is True
