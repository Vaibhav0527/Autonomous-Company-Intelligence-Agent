"""Playwright-based dynamic page discovery and resilient web crawling."""

from backend.app.crawler.discovery import (
    categorize_url,
    discover_links_from_html,
    is_same_company_domain,
    merge_discovered_pages,
    parse_sitemap_urls,
)
from backend.app.crawler.playwright_crawler import DomainCrawlResult, PlaywrightCrawler
from backend.app.crawler.resilience import (
    compute_backoff_seconds,
    detect_bot_blocker,
    is_retryable_status,
)

__all__ = [
    "DomainCrawlResult",
    "PlaywrightCrawler",
    "categorize_url",
    "compute_backoff_seconds",
    "detect_bot_blocker",
    "discover_links_from_html",
    "is_retryable_status",
    "is_same_company_domain",
    "merge_discovered_pages",
    "parse_sitemap_urls",
]
