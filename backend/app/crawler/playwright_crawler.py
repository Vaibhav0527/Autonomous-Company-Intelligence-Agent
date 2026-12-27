"""Playwright-based JavaScript-rendered web crawler with per-domain isolation."""

import asyncio
import contextlib
import time
from collections.abc import Sequence
from dataclasses import dataclass, field

import httpx
from playwright.async_api import (
    Browser,
    BrowserContext,
    Page,
    Route,
    async_playwright,
)
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from backend.app.core.config import Settings, get_settings
from backend.app.core.logging import get_logger
from backend.app.crawler.discovery import (
    discover_links_from_html,
    merge_discovered_pages,
    parse_sitemap_urls,
)
from backend.app.crawler.resilience import (
    compute_backoff_seconds,
    detect_bot_blocker,
    is_retryable_status,
)
from backend.app.schemas.common import PageCategory, StructuredError
from backend.app.schemas.domain import CrawledPage, DiscoveredPage
from backend.app.utils.domain import validate_domain

logger = get_logger(__name__)

_DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)
_BLOCKED_RESOURCE_TYPES = frozenset({"image", "media", "font"})


@dataclass
class DomainCrawlResult:
    """Complete discovery and crawl output for a single company domain."""

    domain: str
    discovered_pages: list[DiscoveredPage] = field(default_factory=list)
    crawled_pages: list[CrawledPage] = field(default_factory=list)
    homepage_success: bool = False
    error: StructuredError | None = None

    @property
    def successful_pages(self) -> list[CrawledPage]:
        """Return only successfully crawled pages."""
        return [page for page in self.crawled_pages if page.success and page.html_content]


class PlaywrightCrawler:
    """Async Playwright crawler supporting JS-rendered sites and resilient retries."""

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()
        self._playwright = None
        self._browser: Browser | None = None

    async def __aenter__(self) -> "PlaywrightCrawler":
        self._playwright = await async_playwright().start()
        self._browser = await self._playwright.chromium.launch(headless=True)
        return self

    async def __aexit__(self, exc_type: object, exc: object, tb: object) -> None:
        if self._browser is not None:
            await self._browser.close()
            self._browser = None
        if self._playwright is not None:
            await self._playwright.stop()
            self._playwright = None

    async def _new_context(self) -> BrowserContext:
        if self._browser is None:
            raise RuntimeError("PlaywrightCrawler must be used as an async context manager.")
        context = await self._browser.new_context(
            user_agent=_DEFAULT_USER_AGENT,
            viewport={"width": 1280, "height": 800},
            locale="en-US",
        )

        async def _route_filter(route: Route) -> None:
            if route.request.resource_type in _BLOCKED_RESOURCE_TYPES:
                await route.abort()
            else:
                await route.continue_()

        await context.route("**/*", _route_filter)
        return context

    async def _fetch_once(
        self,
        context: BrowserContext,
        url: str,
        domain: str,
        category: PageCategory,
    ) -> CrawledPage:
        """Perform a single Playwright navigation attempt."""
        timeout_ms = self._settings.REQUEST_TIMEOUT * 1000
        start = time.perf_counter()
        page: Page = await context.new_page()
        try:
            response = await page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
            # Allow brief client-side hydration without hanging on long-polling sockets.
            with contextlib.suppress(PlaywrightTimeoutError):
                await page.wait_for_load_state("networkidle", timeout=min(5000, timeout_ms))

            status_code = response.status if response is not None else None
            final_url = page.url or url
            html = await page.content()
            elapsed_ms = int((time.perf_counter() - start) * 1000)

            blocker_reason = detect_bot_blocker(status_code, html)
            if blocker_reason is not None:
                return CrawledPage(
                    url=url,
                    final_url=final_url,
                    domain=domain,
                    category=category,
                    status_code=status_code,
                    success=False,
                    html_content=None,
                    error_reason=blocker_reason,
                    elapsed_ms=elapsed_ms,
                )

            if status_code is not None and status_code >= 400:
                return CrawledPage(
                    url=url,
                    final_url=final_url,
                    domain=domain,
                    category=category,
                    status_code=status_code,
                    success=False,
                    html_content=None,
                    error_reason=f"HTTP {status_code}",
                    elapsed_ms=elapsed_ms,
                )

            return CrawledPage(
                url=url,
                final_url=final_url,
                domain=domain,
                category=category,
                status_code=status_code,
                success=True,
                html_content=html,
                elapsed_ms=elapsed_ms,
            )
        except PlaywrightTimeoutError:
            elapsed_ms = int((time.perf_counter() - start) * 1000)
            return CrawledPage(
                url=url,
                domain=domain,
                category=category,
                success=False,
                error_reason=f"Timeout after {self._settings.REQUEST_TIMEOUT}s",
                elapsed_ms=elapsed_ms,
            )
        except PlaywrightError as exc:
            elapsed_ms = int((time.perf_counter() - start) * 1000)
            return CrawledPage(
                url=url,
                domain=domain,
                category=category,
                success=False,
                error_reason=f"Browser navigation error: {str(exc).splitlines()[0]}",
                elapsed_ms=elapsed_ms,
            )
        finally:
            await page.close()

    async def fetch_page(
        self,
        context: BrowserContext,
        url: str,
        domain: str,
        category: PageCategory = PageCategory.OTHER,
    ) -> CrawledPage:
        """Fetch a page with bounded retries on transient network/server errors."""
        last_result: CrawledPage | None = None
        for attempt in range(self._settings.MAX_RETRIES + 1):
            result = await self._fetch_once(context, url, domain, category)
            last_result = result
            if result.success or not is_retryable_status(result.status_code):
                return result
            if attempt < self._settings.MAX_RETRIES:
                delay = compute_backoff_seconds(attempt)
                logger.info(
                    "Retrying page fetch",
                    extra={
                        "domain": domain,
                        "url": url,
                        "attempt": attempt + 1,
                        "delay_s": delay,
                        "reason": result.error_reason,
                    },
                )
                await asyncio.sleep(delay)
        assert last_result is not None
        return last_result

    async def _fetch_sitemap_pages(self, domain: str, max_pages: int) -> list[DiscoveredPage]:
        """Best-effort sitemap.xml discovery using a short httpx request."""
        sitemap_url = f"https://{domain}/sitemap.xml"
        try:
            async with httpx.AsyncClient(timeout=5.0, follow_redirects=True) as client:
                resp = await client.get(sitemap_url, headers={"User-Agent": _DEFAULT_USER_AGENT})
            if resp.status_code == 200 and "<loc>" in resp.text:
                return parse_sitemap_urls(resp.text, domain, max_urls=max_pages * 3)
        except Exception:
            return []
        return []

    async def crawl_domain(
        self,
        raw_domain: str,
        *,
        max_pages: int | None = None,
    ) -> DomainCrawlResult:
        """Discover relevant pages and crawl a single domain with isolated error handling."""
        domain = validate_domain(raw_domain)
        page_limit = max_pages or self._settings.MAX_PAGES_PER_DOMAIN
        homepage_url = f"https://{domain}/"

        context = await self._new_context()
        try:
            homepage = await self.fetch_page(context, homepage_url, domain, PageCategory.HOME)
            if not homepage.success or not homepage.html_content:
                return DomainCrawlResult(
                    domain=domain,
                    discovered_pages=[
                        DiscoveredPage(
                            url=homepage_url,
                            domain=domain,
                            category=PageCategory.HOME,
                            priority_score=1.0,
                            discovered_from="seed",
                        )
                    ],
                    crawled_pages=[homepage],
                    homepage_success=False,
                    error=StructuredError(
                        error_code="HOMEPAGE_CRAWL_FAILED",
                        message=homepage.error_reason or "Failed to fetch homepage.",
                        stage="crawl",
                        domain=domain,
                        retryable=is_retryable_status(homepage.status_code),
                    ),
                )

            base_url = str(homepage.final_url or homepage_url)
            html_links = discover_links_from_html(
                homepage.html_content,
                base_url,
                domain,
                max_pages=page_limit,
            )

            sitemap_links: list[DiscoveredPage] = []
            if len(html_links) < page_limit:
                sitemap_links = await self._fetch_sitemap_pages(domain, page_limit)

            home_seed = [
                DiscoveredPage(
                    url=base_url,
                    domain=domain,
                    category=PageCategory.HOME,
                    priority_score=1.0,
                    discovered_from="seed",
                )
            ]
            discovered = merge_discovered_pages(
                home_seed,
                html_links,
                sitemap_links,
                max_pages=page_limit,
            )

            # Skip re-fetching the homepage URL we already captured.
            homepage_variants = {homepage_url.rstrip("/"), base_url.rstrip("/")}
            targets = [p for p in discovered if str(p.url).rstrip("/") not in homepage_variants]

            page_sem = asyncio.Semaphore(3)

            async def _crawl_target(target: DiscoveredPage) -> CrawledPage:
                async with page_sem:
                    return await self.fetch_page(context, str(target.url), domain, target.category)

            subpages = await asyncio.gather(*(_crawl_target(t) for t in targets))
            all_crawled = [homepage, *subpages]

            logger.info(
                "Completed domain crawl",
                extra={
                    "domain": domain,
                    "discovered": len(discovered),
                    "crawled": len(all_crawled),
                    "succeeded": sum(1 for c in all_crawled if c.success),
                },
            )
            return DomainCrawlResult(
                domain=domain,
                discovered_pages=discovered,
                crawled_pages=all_crawled,
                homepage_success=True,
            )
        except Exception as exc:
            logger.exception("Unexpected crawler failure", extra={"domain": domain})
            return DomainCrawlResult(
                domain=domain,
                homepage_success=False,
                error=StructuredError(
                    error_code="CRAWLER_UNEXPECTED_ERROR",
                    message=str(exc),
                    stage="crawl",
                    domain=domain,
                    retryable=True,
                ),
            )
        finally:
            await context.close()

    async def crawl_domains(
        self,
        domains: Sequence[str],
        *,
        max_pages_per_domain: int | None = None,
    ) -> list[DomainCrawlResult]:
        """Crawl multiple domains concurrently with independent failure isolation."""
        sem = asyncio.Semaphore(self._settings.MAX_CONCURRENT_DOMAINS)

        async def _run(domain: str) -> DomainCrawlResult:
            async with sem:
                return await self.crawl_domain(domain, max_pages=max_pages_per_domain)

        return list(await asyncio.gather(*(_run(d) for d in domains)))
