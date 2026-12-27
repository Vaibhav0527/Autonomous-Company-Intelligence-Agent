"""Live Playwright browser verification against the three mandatory domains."""

import pytest

from backend.app.core.config import Settings
from backend.app.crawler.playwright_crawler import PlaywrightCrawler


@pytest.mark.live
@pytest.mark.asyncio
async def test_live_crawl_mandatory_domains() -> None:
    """Run real headless Chromium against postman.com, supabase.com, and vapi.ai."""
    settings = Settings(
        _env_file=None,
        MAX_PAGES_PER_DOMAIN=4,
        MAX_CONCURRENT_DOMAINS=3,
        REQUEST_TIMEOUT=30,
        MAX_RETRIES=1,
    )
    domains = ["postman.com", "supabase.com", "vapi.ai"]

    async with PlaywrightCrawler(settings) as crawler:
        results = await crawler.crawl_domains(domains)

    assert len(results) == 3
    for res in results:
        assert res.homepage_success is True, f"{res.domain} homepage failed: {res.error}"
        assert len(res.discovered_pages) >= 2, f"{res.domain} discovered too few pages"
        assert len(res.successful_pages) >= 1, f"{res.domain} had no successful crawled pages"
        home_html = res.successful_pages[0].html_content or ""
        assert len(home_html) > 1000, f"{res.domain} homepage HTML unexpectedly short"
