"""Playwright-based JavaScript-rendered web crawler with per-domain isolation."""

import asyncio
import contextlib
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from urllib.parse import urlparse

from playwright.async_api import (
    Browser,
    BrowserContext,
    Page,
    Request,
    Route,
    async_playwright,
)
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from backend.app.core.config import Settings, get_settings
from backend.app.core.exceptions import DomainValidationError
from backend.app.core.logging import get_logger
from backend.app.crawler.discovery import (
    discover_links_from_html,
    merge_discovered_pages,
    parse_sitemap_urls,
)
from backend.app.crawler.extractor import extract_page_signals
from backend.app.crawler.network_safety import is_safe_url, safe_http_get
from backend.app.crawler.resilience import (
    compute_backoff_seconds,
    detect_bot_blocker,
    is_retryable_status,
    parse_retry_after,
)
from backend.app.crawler.robots import RobotsPolicy, fetch_robots_policy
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
_DEFAULT_MAX_REDIRECTS = 5


class HostScheduler:
    """Serializes per-host request pacing so concurrent tasks respect crawl delays."""

    def __init__(self, delay_seconds: float | None = None) -> None:
        self._delay = delay_seconds if delay_seconds and delay_seconds > 0 else 0.0
        self._locks: dict[str, asyncio.Lock] = {}
        self._last_request: dict[str, float] = {}

    async def wait_turn(self, url: str) -> None:
        """Wait until the per-host crawl delay has elapsed before issuing a request."""
        if self._delay <= 0.0:
            return
        host = (urlparse(url).hostname or "").lower()
        lock = self._locks.setdefault(host, asyncio.Lock())
        async with lock:
            now = time.monotonic()
            last = self._last_request.get(host)
            if last is not None:
                remaining = self._delay - (now - last)
                if remaining > 0:
                    await asyncio.sleep(remaining)
            self._last_request[host] = time.monotonic()


def _redirect_hop_count(request: Request) -> int:
    """Count redirect hops leading to this Playwright request."""
    hops = 0
    current = request.redirected_from
    while current is not None:
        hops += 1
        current = current.redirected_from
    return hops


@dataclass
class DomainCrawlResult:
    """Complete discovery and crawl output for a single company domain."""

    domain: str
    discovered_pages: list[DiscoveredPage] = field(default_factory=list)
    all_discovered_pages: list[DiscoveredPage] = field(default_factory=list)
    crawled_pages: list[CrawledPage] = field(default_factory=list)
    skipped_by_robots: list[str] = field(default_factory=list)
    homepage_success: bool = False
    robots_found: bool = False
    retry_count: int = 0
    elapsed_ms: int = 0
    error: StructuredError | None = None

    @property
    def successful_pages(self) -> list[CrawledPage]:
        """Return only successfully crawled pages."""
        return [page for page in self.crawled_pages if page.success and page.html_content]


class PlaywrightCrawler:
    """Async Playwright crawler supporting JS-rendered sites and resilient retries."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        allow_localhost: bool = False,
        max_redirects: int = _DEFAULT_MAX_REDIRECTS,
    ) -> None:
        self._settings = settings or get_settings()
        self._allow_localhost = allow_localhost
        self._max_redirects = max_redirects
        self._playwright = None
        self._browser: Browser | None = None

    async def __aenter__(self) -> "PlaywrightCrawler":
        self._playwright = await async_playwright().start()
        self._browser = await self._playwright.chromium.launch(headless=True)
        return self

    async def __aexit__(self, exc_type: object, exc: object, tb: object) -> None:
        with contextlib.suppress(Exception):
            if self._browser is not None:
                await self._browser.close()
                self._browser = None
        with contextlib.suppress(Exception):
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
            req = route.request
            req_url = req.url
            safe, reason = is_safe_url(req_url, allow_localhost=self._allow_localhost)
            if not safe:
                logger.warning(
                    "Blocked unsafe browser request",
                    extra={"url": req_url, "reason": reason},
                )
                await route.abort("blockedbyclient")
                return

            if req.is_navigation_request() and _redirect_hop_count(req) > self._max_redirects:
                logger.warning(
                    "Blocked excessive redirect chain",
                    extra={"url": req_url, "max_redirects": self._max_redirects},
                )
                await route.abort("failed")
                return

            if req.resource_type in _BLOCKED_RESOURCE_TYPES:
                await route.abort()
            else:
                await route.continue_()

        await context.route("**/*", _route_filter)
        return context

    async def _scroll_for_lazy_content(self, page: Page) -> None:
        """Scroll down in bounded steps to trigger lazy-loaded sections and footers."""
        with contextlib.suppress(PlaywrightError):
            await page.evaluate(
                """async () => {
                    const h = document.body ? document.body.scrollHeight : 0;
                    if (h <= 0) return;
                    window.scrollTo(0, Math.floor(h * 0.5));
                    await new Promise(r => setTimeout(r, 150));
                    window.scrollTo(0, h);
                    await new Promise(r => setTimeout(r, 150));
                }"""
            )

    async def _fetch_once(
        self,
        context: BrowserContext,
        url: str,
        domain: str,
        category: PageCategory,
    ) -> tuple[CrawledPage, float | None]:
        """Perform a single Playwright navigation attempt."""
        safe, reason = is_safe_url(url, allow_localhost=self._allow_localhost)
        if not safe:
            return (
                CrawledPage(
                    url=url,
                    domain=domain,
                    category=category,
                    success=False,
                    error_reason=reason or "Blocked unsafe destination",
                    elapsed_ms=0,
                ),
                None,
            )

        timeout_ms = self._settings.REQUEST_TIMEOUT * 1000
        start = time.perf_counter()
        page: Page = await context.new_page()
        try:
            response = await page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
            with contextlib.suppress(PlaywrightTimeoutError):
                await page.wait_for_load_state("networkidle", timeout=min(4000, timeout_ms))

            await self._scroll_for_lazy_content(page)

            status_code = response.status if response is not None else None
            headers = response.headers if response is not None else {}
            retry_after = parse_retry_after(headers)
            final_url = page.url or url
            final_safe, final_reason = is_safe_url(
                final_url,
                allow_localhost=self._allow_localhost,
            )
            if not final_safe:
                elapsed_ms = int((time.perf_counter() - start) * 1000)
                return (
                    CrawledPage(
                        url=url,
                        final_url=final_url,
                        domain=domain,
                        category=category,
                        status_code=status_code,
                        success=False,
                        error_reason=final_reason or "Blocked unsafe redirect",
                        elapsed_ms=elapsed_ms,
                    ),
                    None,
                )

            html = await page.content()
            elapsed_ms = int((time.perf_counter() - start) * 1000)

            blocker_reason = detect_bot_blocker(status_code, html)
            if blocker_reason is not None:
                return (
                    CrawledPage(
                        url=url,
                        final_url=final_url,
                        domain=domain,
                        category=category,
                        status_code=status_code,
                        success=False,
                        html_content=None,
                        error_reason=blocker_reason,
                        elapsed_ms=elapsed_ms,
                    ),
                    retry_after,
                )

            if status_code is not None and status_code >= 400:
                return (
                    CrawledPage(
                        url=url,
                        final_url=final_url,
                        domain=domain,
                        category=category,
                        status_code=status_code,
                        success=False,
                        html_content=None,
                        error_reason=f"HTTP {status_code}",
                        elapsed_ms=elapsed_ms,
                    ),
                    retry_after,
                )

            signals = extract_page_signals(html, final_url)
            return (
                CrawledPage(
                    url=url,
                    final_url=final_url,
                    domain=domain,
                    category=category,
                    status_code=status_code,
                    success=True,
                    html_content=html,
                    title=signals.title,
                    meta_description=signals.meta_description,
                    visible_text=signals.visible_text,
                    html_regions=signals.html_regions,
                    mailto_links=signals.mailto_links,
                    linkedin_links=signals.linkedin_links,
                    elapsed_ms=elapsed_ms,
                ),
                None,
            )
        except PlaywrightTimeoutError:
            elapsed_ms = int((time.perf_counter() - start) * 1000)
            return (
                CrawledPage(
                    url=url,
                    domain=domain,
                    category=category,
                    success=False,
                    error_reason=f"Timeout after {self._settings.REQUEST_TIMEOUT}s",
                    elapsed_ms=elapsed_ms,
                ),
                None,
            )
        except PlaywrightError as exc:
            elapsed_ms = int((time.perf_counter() - start) * 1000)
            return (
                CrawledPage(
                    url=url,
                    domain=domain,
                    category=category,
                    success=False,
                    error_reason=f"Browser navigation error: {str(exc).splitlines()[0]}",
                    elapsed_ms=elapsed_ms,
                ),
                None,
            )
        finally:
            with contextlib.suppress(Exception):
                await page.close()

    async def fetch_page(
        self,
        context: BrowserContext,
        url: str,
        domain: str,
        category: PageCategory = PageCategory.OTHER,
        *,
        scheduler: HostScheduler | None = None,
    ) -> CrawledPage:
        """Fetch a page with bounded retries on transient network/server errors."""
        last_result: CrawledPage | None = None
        for attempt in range(self._settings.MAX_RETRIES + 1):
            if scheduler is not None:
                await scheduler.wait_turn(url)
            result, retry_after = await self._fetch_once(context, url, domain, category)
            last_result = result.model_copy(update={"retry_count": attempt})
            if last_result.success or not is_retryable_status(last_result.status_code):
                return last_result
            if attempt < self._settings.MAX_RETRIES:
                delay = (
                    retry_after
                    if retry_after is not None
                    else compute_backoff_seconds(attempt)
                )
                logger.info(
                    "Retrying page fetch",
                    extra={
                        "domain": domain,
                        "url": url,
                        "attempt": attempt + 1,
                        "delay_s": delay,
                        "reason": last_result.error_reason,
                    },
                )
                await asyncio.sleep(delay)
        assert last_result is not None
        return last_result

    async def _fetch_sitemap_pages(self, domain: str, max_pages: int) -> list[DiscoveredPage]:
        """Best-effort sitemap.xml discovery with hop-by-hop redirect validation."""
        sitemap_url = f"https://{domain}/sitemap.xml"
        try:
            resp = await safe_http_get(
                sitemap_url,
                headers={"User-Agent": _DEFAULT_USER_AGENT},
                timeout=5.0,
                max_redirects=self._max_redirects,
                allow_localhost=self._allow_localhost,
            )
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
        max_depth: int | None = None,
        seed_url: str | None = None,
    ) -> DomainCrawlResult:
        """Discover relevant pages and crawl a single domain with isolated error handling."""
        domain_start = time.perf_counter()
        try:
            domain = validate_domain(raw_domain)
        except DomainValidationError as exc:
            return DomainCrawlResult(
                domain=raw_domain,
                homepage_success=False,
                elapsed_ms=int((time.perf_counter() - domain_start) * 1000),
                error=StructuredError(
                    error_code=exc.error_code,
                    message=exc.message,
                    stage="validation",
                    domain=raw_domain,
                    retryable=False,
                ),
            )

        page_limit = max_pages or self._settings.MAX_PAGES_PER_DOMAIN
        depth_limit = max_depth or self._settings.MAX_CRAWL_DEPTH
        homepage_url = seed_url or f"https://{domain}/"

        robots_policy = (
            await fetch_robots_policy(
                domain,
                max_redirects=self._max_redirects,
                allow_localhost=self._allow_localhost,
            )
            if self._settings.RESPECT_ROBOTS_TXT and seed_url is None
            else RobotsPolicy(domain=domain, found=False)
        )
        scheduler = HostScheduler(robots_policy.crawl_delay)

        skipped_by_robots: list[str] = []
        if not robots_policy.can_fetch(homepage_url):
            skipped_by_robots.append(homepage_url)
            return DomainCrawlResult(
                domain=domain,
                skipped_by_robots=skipped_by_robots,
                homepage_success=False,
                robots_found=robots_policy.found,
                elapsed_ms=int((time.perf_counter() - domain_start) * 1000),
                error=StructuredError(
                    error_code="ROBOTS_DISALLOWED",
                    message="Homepage disallowed by robots.txt",
                    stage="crawl",
                    domain=domain,
                    retryable=False,
                ),
            )

        context: BrowserContext | None = None
        try:
            context = await self._new_context()
            homepage = await self.fetch_page(
                context,
                homepage_url,
                domain,
                PageCategory.HOME,
                scheduler=scheduler,
            )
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
                    all_discovered_pages=[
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
                    robots_found=robots_policy.found,
                    retry_count=homepage.retry_count,
                    elapsed_ms=int((time.perf_counter() - domain_start) * 1000),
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
                max_pages=None,
                discovered_from="homepage",
            )

            sitemap_links: list[DiscoveredPage] = []
            if len(html_links) < page_limit and seed_url is None:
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
            all_discovered = merge_discovered_pages(
                home_seed,
                html_links,
                sitemap_links,
                max_pages=len(home_seed) + len(html_links) + len(sitemap_links),
            )
            discovered = all_discovered[:page_limit]

            visited_urls = {homepage_url.rstrip("/"), base_url.rstrip("/")}
            all_crawled = [homepage]
            page_sem = asyncio.Semaphore(3)

            async def _crawl_batch(targets: list[DiscoveredPage]) -> list[CrawledPage]:
                permitted: list[DiscoveredPage] = []
                for target in targets:
                    target_str = str(target.url)
                    if not robots_policy.can_fetch(target_str):
                        skipped_by_robots.append(target_str)
                        continue
                    permitted.append(target)

                async def _crawl_one(t: DiscoveredPage) -> CrawledPage:
                    async with page_sem:
                        return await self.fetch_page(
                            context,
                            str(t.url),
                            domain,
                            t.category,
                            scheduler=scheduler,
                        )

                return list(await asyncio.gather(*(_crawl_one(t) for t in permitted)))

            depth1_targets = [p for p in discovered if str(p.url).rstrip("/") not in visited_urls]
            for t in depth1_targets:
                visited_urls.add(str(t.url).rstrip("/"))
            depth1_results = await _crawl_batch(depth1_targets)
            all_crawled.extend(depth1_results)

            current_depth = 1
            frontier = depth1_results
            while current_depth < depth_limit and len(all_crawled) < page_limit and frontier:
                current_depth += 1
                secondary_candidates: list[DiscoveredPage] = []
                for crawled in frontier:
                    if not crawled.success or not crawled.html_content:
                        continue
                    sub_base = str(crawled.final_url or crawled.url)
                    sub_links = discover_links_from_html(
                        crawled.html_content,
                        sub_base,
                        domain,
                        max_pages=None,
                        discovered_from=f"depth_{current_depth}",
                    )
                    secondary_candidates.extend(sub_links)

                all_discovered = merge_discovered_pages(
                    all_discovered,
                    secondary_candidates,
                    max_pages=len(all_discovered) + len(secondary_candidates),
                )
                new_targets = [
                    p
                    for p in merge_discovered_pages(secondary_candidates, max_pages=page_limit)
                    if str(p.url).rstrip("/") not in visited_urls
                ]
                remaining_budget = page_limit - len(all_crawled)
                new_targets = new_targets[:remaining_budget]
                if not new_targets:
                    break

                for t in new_targets:
                    visited_urls.add(str(t.url).rstrip("/"))
                discovered = merge_discovered_pages(
                    discovered,
                    new_targets,
                    max_pages=page_limit,
                )
                frontier = await _crawl_batch(new_targets)
                all_crawled.extend(frontier)

            total_ms = int((time.perf_counter() - domain_start) * 1000)
            total_retries = sum(c.retry_count for c in all_crawled)
            logger.info(
                "Completed domain crawl",
                extra={
                    "domain": domain,
                    "all_discovered": len(all_discovered),
                    "selected": len(discovered),
                    "crawled": len(all_crawled),
                    "succeeded": sum(1 for c in all_crawled if c.success),
                    "retries": total_retries,
                    "skipped_robots": len(skipped_by_robots),
                    "elapsed_ms": total_ms,
                },
            )
            return DomainCrawlResult(
                domain=domain,
                discovered_pages=discovered,
                all_discovered_pages=all_discovered,
                crawled_pages=all_crawled,
                skipped_by_robots=skipped_by_robots,
                homepage_success=True,
                robots_found=robots_policy.found,
                retry_count=total_retries,
                elapsed_ms=total_ms,
            )
        except Exception as exc:
            logger.exception("Unexpected crawler failure", extra={"domain": domain})
            return DomainCrawlResult(
                domain=domain,
                homepage_success=False,
                robots_found=robots_policy.found,
                elapsed_ms=int((time.perf_counter() - domain_start) * 1000),
                error=StructuredError(
                    error_code="CRAWLER_UNEXPECTED_ERROR",
                    message=str(exc),
                    stage="crawl",
                    domain=domain,
                    retryable=True,
                ),
            )
        finally:
            if context is not None:
                with contextlib.suppress(Exception):
                    await context.close()

    async def crawl_domains(
        self,
        domains: Sequence[str],
        *,
        max_pages_per_domain: int | None = None,
        max_depth: int | None = None,
        on_domain_complete: Callable[[DomainCrawlResult], Awaitable[None] | None] | None = None,
    ) -> list[DomainCrawlResult]:
        """Crawl multiple domains concurrently with independent failure isolation."""
        sem = asyncio.Semaphore(self._settings.MAX_CONCURRENT_DOMAINS)
        results_by_idx: dict[int, DomainCrawlResult] = {}

        async def _run(idx: int, raw_domain: str) -> tuple[int, DomainCrawlResult]:
            async with sem:
                try:
                    res = await self.crawl_domain(
                        raw_domain,
                        max_pages=max_pages_per_domain,
                        max_depth=max_depth,
                    )
                except Exception as exc:
                    res = DomainCrawlResult(
                        domain=raw_domain,
                        homepage_success=False,
                        error=StructuredError(
                            error_code="DOMAIN_ISOLATION_ERROR",
                            message=str(exc),
                            stage="crawl",
                            domain=raw_domain,
                            retryable=False,
                        ),
                    )
                return idx, res

        tasks = [asyncio.create_task(_run(i, d)) for i, d in enumerate(domains)]
        for coro in asyncio.as_completed(tasks):
            idx, res = await coro
            results_by_idx[idx] = res
            if on_domain_complete is not None:
                maybe_awaitable = on_domain_complete(res)
                if asyncio.iscoroutine(maybe_awaitable):
                    await maybe_awaitable

        return [results_by_idx[i] for i in range(len(domains))]
