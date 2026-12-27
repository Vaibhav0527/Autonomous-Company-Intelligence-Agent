"""Unit tests for crawler resilience, bot-blocker detection, and JS rendering."""

import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from backend.app.core.config import Settings
from backend.app.crawler.playwright_crawler import PlaywrightCrawler
from backend.app.crawler.resilience import (
    compute_backoff_seconds,
    detect_bot_blocker,
    is_retryable_status,
)


class _QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return


def test_detect_bot_blocker_avoids_false_positives_on_large_pages() -> None:
    """Large normal pages mentioning Cloudflare should not be flagged as blocked."""
    large_normal_html = "<html><body>" + ("Cloudflare documentation " * 2000) + "</body></html>"
    assert detect_bot_blocker(200, large_normal_html) is None

    interstitial = (
        "<html><title>Just a moment...</title><body>cf-browser-verification</body></html>"
    )
    assert detect_bot_blocker(403, interstitial) is not None
    assert detect_bot_blocker(429, None) is not None


def test_retryable_status_and_backoff() -> None:
    """429/5xx/None should be retryable; 404/403 should not."""
    assert is_retryable_status(None) is True
    assert is_retryable_status(429) is True
    assert is_retryable_status(503) is True
    assert is_retryable_status(404) is False
    assert is_retryable_status(403) is False

    assert compute_backoff_seconds(0, base=1.0, cap=5.0) == 1.0
    assert compute_backoff_seconds(3, base=1.0, cap=5.0) == 5.0


@pytest.mark.asyncio
async def test_playwright_renders_javascript_local_http(tmp_path: Path) -> None:
    """Verify real Playwright Chromium executes client-side JS over HTTP."""
    html_file = tmp_path / "js_test.html"
    html_file.write_text(
        """
        <!doctype html>
        <html>
          <body>
            <div id="app">loading</div>
            <script>
              document.getElementById("app").textContent = "Hydrated LeadScope Content";
            </script>
          </body>
        </html>
        """,
        encoding="utf-8",
    )
    handler = partial(_QuietHandler, directory=str(tmp_path))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        settings = Settings(_env_file=None, REQUEST_TIMEOUT=10, MAX_RETRIES=0)
        async with PlaywrightCrawler(settings, allow_localhost=True) as crawler:
            context = await crawler._new_context()
            try:
                result = await crawler.fetch_page(
                    context,
                    f"http://127.0.0.1:{port}/js_test.html",
                    "example.com",
                )
            finally:
                await context.close()
    finally:
        server.shutdown()
        server.server_close()

    assert result.success is True
    assert result.status_code == 200
    assert result.html_content is not None
    assert "Hydrated LeadScope Content" in result.html_content
