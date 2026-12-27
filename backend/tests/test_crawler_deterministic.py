"""Deterministic tests for redirects, SSRF, 404/403/429/CAPTCHA, timeouts, JS & lazy load."""

import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from backend.app.core.config import Settings
from backend.app.crawler.discovery import discover_links_from_html
from backend.app.crawler.extractor import extract_page_signals
from backend.app.crawler.network_safety import is_safe_url
from backend.app.crawler.playwright_crawler import PlaywrightCrawler


class _ScenarioHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/":
            body = b"""
            <!doctype html>
            <html>
              <head>
                <title>TestCo Home</title>
                <meta name="description" content="TestCo builds developer tools.">
              </head>
              <body>
                <header><nav>
                  <a href="/about">About</a>
                  <a href="/about/">About Duplicate</a>
                  <a href="/about?utm_source=nav">About UTM</a>
                  <a href="/old-about">Old About Redirect</a>
                  <a href="/broken">Broken Link</a>
                  <a href="/captcha">Captcha Page</a>
                </nav></header>
                <main style="min-height: 2000px;"><div id="js-root">loading...</div></main>
                <footer id="lazy-footer"></footer>
                <script>
                  document.getElementById("js-root").textContent = "Rendered by JS";
                  window.addEventListener("scroll", () => {
                    document.getElementById("lazy-footer").innerHTML =
                      '<a href="mailto:hello@testco.example">Email</a>' +
                      '<a href="https://www.linkedin.com/company/testco">LinkedIn</a>';
                  });
                </script>
              </body>
            </html>
            """
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/about":
            body = b"""
            <html><head><title>About TestCo</title></head>
            <body><main><p>Leadership team page</p><a href="/team">Team</a></main></body></html>
            """
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/team":
            body = (
                b"<html><head><title>Team</title></head>"
                b"<body><main>Founders</main></body></html>"
            )
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/old-about":
            self.send_response(302)
            self.send_header("Location", "/about")
            self.end_headers()
        elif self.path == "/ssrf-redirect":
            self.send_response(302)
            self.send_header("Location", "http://169.254.169.254/latest/meta-data/")
            self.end_headers()
        elif self.path == "/broken":
            self.send_response(404)
            self.end_headers()
            self.wfile.write(b"Not Found")
        elif self.path == "/captcha":
            self.send_response(403)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(
                b"<html><title>Just a moment...</title>"
                b"<body><div class='g-recaptcha'>Verify you are human</div></body></html>"
            )
        elif self.path == "/rate-limit":
            self.send_response(429)
            self.send_header("Retry-After", "0")
            self.end_headers()
            self.wfile.write(b"Too Many Requests")
        elif self.path == "/slow":
            time.sleep(2.5)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"<html><body>Slow</body></html>")
        else:
            self.send_response(404)
            self.end_headers()


@pytest.fixture
def local_test_server() -> str:
    """Start a local ThreadingHTTPServer for deterministic Playwright tests."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), _ScenarioHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.shutdown()
        server.server_close()


def test_network_safety_blocks_private_localhost_and_dns_ssrf(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """is_safe_url must block private IPs, localhost, file://, and private DNS resolutions."""
    assert is_safe_url("http://127.0.0.1/admin")[0] is False
    assert is_safe_url("http://169.254.169.254/latest/meta-data")[0] is False
    assert is_safe_url("http://10.0.0.5/")[0] is False
    assert is_safe_url("http://localhost:8000/")[0] is False
    assert is_safe_url("http://service.internal/")[0] is False
    assert is_safe_url("file:///etc/passwd")[0] is False

    def _fake_private_dns(*args: object, **kwargs: object) -> list[tuple[object, ...]]:
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.168.1.50", 443))]

    monkeypatch.setattr(socket, "getaddrinfo", _fake_private_dns)
    safe, reason = is_safe_url("https://rebind.example.com/")
    assert safe is False
    assert reason is not None and "non-public IP" in reason


def test_discovery_deduplicates_utm_and_trailing_slashes() -> None:
    """Tracking params and trailing slashes should deduplicate to one canonical URL."""
    html = """
    <a href="/about">About</a>
    <a href="/about/">About Slash</a>
    <a href="/about?utm_source=twitter&utm_medium=social">About UTM</a>
    <a href="/blog?page=1">P1</a>
    <a href="/blog?page=2">P2</a>
    <a href="/blog?page=3">P3</a>
    """
    pages = discover_links_from_html(
        html,
        "https://example.com/",
        "example.com",
        max_pages=10,
        max_pagination=1,
    )
    urls = [str(p.url) for p in pages]
    assert urls.count("https://example.com/about") == 1
    assert sum(1 for u in urls if "page=" in u) == 1


def test_extract_page_signals_captures_regions_mailto_and_linkedin() -> None:
    """extract_page_signals should extract title, meta, regions, mailto, and LinkedIn."""
    html = """
    <html>
      <head><title>Acme Corp</title><meta name="description" content="Acme AI"></head>
      <body>
        <header>Nav Menu</header>
        <main>Main Content <a href="mailto:Sales@Acme.com">Contact</a></main>
        <footer><a href="https://linkedin.com/company/acme-corp/">LI</a></footer>
      </body>
    </html>
    """
    signals = extract_page_signals(html, "https://acme.com/")
    assert signals.title == "Acme Corp"
    assert signals.meta_description == "Acme AI"
    assert "header" in signals.html_regions
    assert "main" in signals.html_regions
    assert "footer" in signals.html_regions
    assert signals.mailto_links == ["sales@acme.com"]
    assert signals.linkedin_links == ["https://www.linkedin.com/company/acme-corp"]


@pytest.mark.asyncio
async def test_playwright_handles_js_lazy_load_redirects_404_captcha_429_timeout_ssrf(
    local_test_server: str,
) -> None:
    """Deterministic end-to-end browser test covering all Phase 2 failure & rendering cases."""
    settings = Settings(
        _env_file=None,
        REQUEST_TIMEOUT=5,
        MAX_RETRIES=1,
        MAX_PAGES_PER_DOMAIN=6,
        MAX_CRAWL_DEPTH=2,
        RESPECT_ROBOTS_TXT=False,
    )
    async with PlaywrightCrawler(settings, allow_localhost=True) as crawler:
        context = await crawler._new_context()
        try:
            home = await crawler.fetch_page(context, f"{local_test_server}/", "127.0.0.1")
            assert home.success is True
            assert home.title == "TestCo Home"
            assert home.meta_description == "TestCo builds developer tools."
            assert "Rendered by JS" in (home.visible_text or "")
            assert "hello@testco.example" in home.mailto_links
            assert "https://www.linkedin.com/company/testco" in home.linkedin_links

            redirected = await crawler.fetch_page(
                context, f"{local_test_server}/old-about", "127.0.0.1"
            )
            assert redirected.success is True
            assert str(redirected.final_url) == f"{local_test_server}/about"

            broken = await crawler.fetch_page(
                context, f"{local_test_server}/broken", "127.0.0.1"
            )
            assert broken.success is False
            assert broken.status_code == 404

            captcha = await crawler.fetch_page(
                context, f"{local_test_server}/captcha", "127.0.0.1"
            )
            assert captcha.success is False
            assert captcha.status_code == 403
            assert captcha.error_reason is not None

            rate_limited = await crawler.fetch_page(
                context, f"{local_test_server}/rate-limit", "127.0.0.1"
            )
            assert rate_limited.success is False
            assert rate_limited.status_code == 429

            ssrf = await crawler.fetch_page(
                context, f"{local_test_server}/ssrf-redirect", "127.0.0.1"
            )
            assert ssrf.success is False
            assert ssrf.error_reason is not None
        finally:
            await context.close()

    # Verify timeout handling with a 1-second timeout setting (simulated via direct override)
    timeout_settings = Settings(
        _env_file=None,
        REQUEST_TIMEOUT=5,
        MAX_RETRIES=0,
        RESPECT_ROBOTS_TXT=False,
    )
    # Bypass field ge=5 only in object attribute for fast 1s deterministic timeout test
    object.__setattr__(timeout_settings, "REQUEST_TIMEOUT", 1)
    async with PlaywrightCrawler(timeout_settings, allow_localhost=True) as crawler:
        context = await crawler._new_context()
        try:
            timed_out = await crawler.fetch_page(
                context, f"{local_test_server}/slow", "127.0.0.1"
            )
            assert timed_out.success is False
            assert timed_out.error_reason is not None
            assert "Timeout" in timed_out.error_reason
        finally:
            await context.close()
