"""Playwright-based dynamic page discovery and resilient web crawling."""

from backend.app.crawler.discovery import (
    categorize_url,
    discover_links_from_html,
    is_pagination_url,
    is_same_company_domain,
    merge_discovered_pages,
    parse_sitemap_urls,
)
from backend.app.crawler.extractor import PageSignals, extract_page_signals
from backend.app.crawler.network_safety import is_safe_url, safe_http_get
from backend.app.crawler.playwright_crawler import (
    DomainCrawlResult,
    HostScheduler,
    PlaywrightCrawler,
)
from backend.app.crawler.resilience import (
    compute_backoff_seconds,
    detect_bot_blocker,
    is_retryable_status,
    parse_retry_after,
)
from backend.app.crawler.robots import RobotsPolicy, fetch_robots_policy

__all__ = [
    "DomainCrawlResult",
    "HostScheduler",
    "PageSignals",
    "PlaywrightCrawler",
    "RobotsPolicy",
    "categorize_url",
    "compute_backoff_seconds",
    "detect_bot_blocker",
    "discover_links_from_html",
    "extract_page_signals",
    "fetch_robots_policy",
    "is_pagination_url",
    "is_retryable_status",
    "is_safe_url",
    "is_same_company_domain",
    "merge_discovered_pages",
    "parse_retry_after",
    "parse_sitemap_urls",
    "safe_http_get",
]
