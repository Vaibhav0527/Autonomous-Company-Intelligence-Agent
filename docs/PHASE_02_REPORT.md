# LeadScope — Phase 2 Report

## 1. Implemented Functionality

Phase 2 delivers the asynchronous Playwright crawler, dynamic page discovery, SSRF/network safety, `robots.txt` compliance, signal extraction, and CLI `--crawl-only` mode:

- **SSRF & Network Safety (`backend/app/crawler/network_safety.py`)**:
  - `is_safe_url()` restricts schemes to `http`/`https`, blocks `localhost`, `.local`/`.internal`/`.arpa` hostnames, blocks private/loopback/link-local/reserved/multicast IP literals, and resolves DNS via `socket.getaddrinfo` to block DNS-to-private-IP SSRF.
  - Enforced both before navigation and inside Playwright's `context.route("**/*", ...)` filter so unsafe HTTP redirects (e.g., `302` to `169.254.169.254`) are aborted at the browser network layer.
- **Responsible `robots.txt` Enforcement (`backend/app/crawler/robots.py`)**:
  - `fetch_robots_policy()` fetches `/robots.txt` with `httpx`, parses rules via `RobotFileParser`, caps `Crawl-delay` at `3.0s`, and skips disallowed URLs gracefully while failing open on 404s.
- **Dynamic Page Discovery & Deduplication (`backend/app/crawler/discovery.py`)**:
  - `discover_links_from_html()` and `parse_sitemap_urls()` normalize URLs (stripping fragments, trailing slashes, and `utm_*`/`fbclid`/`gclid` tracking params), filter non-HTML assets and auth/legal noise, bound pagination URLs (`max_pagination`), and score pages across `HOME`, `ABOUT`, `TEAM`, `CONTACT`, `PRICING`, `PRODUCT`, `CUSTOMERS`, `CAREERS`, and `BLOG`.
- **HTML Signal Extraction (`backend/app/crawler/extractor.py`)**:
  - `extract_page_signals()` extracts `title`, `meta_description`, `visible_text`, structural `html_regions` (`header`, `main`, `footer`), `mailto_links`, and `linkedin_links` with source URLs.
- **Async Playwright Crawler (`backend/app/crawler/playwright_crawler.py`)**:
  - Shared headless Chromium browser with isolated `BrowserContext` per domain, `try/finally` cleanup, bounded concurrent domain execution (`MAX_CONCURRENT_DOMAINS`), configurable crawl depth (`MAX_CRAWL_DEPTH`) and page budget (`MAX_PAGES_PER_DOMAIN`), bounded lazy-load scrolling, exponential backoff + `Retry-After` support, and bot-blocker/CAPTCHA detection (`resilience.py`) without attempting bypass.
- **CLI Crawl-Only Mode (`backend/app/cli.py`)**:
  - Added `--crawl-only`, `--max-pages`, `--max-depth`, and `--output` for independent crawler testing.

## 2. Live Crawl Results (`postman.com`, `supabase.com`, `vapi.ai`)

Executed via:
`.\.venv\Scripts\python.exe main.py --crawl-only --domains postman.com supabase.com vapi.ai --max-pages 5 --max-depth 2 --output outputs/phase2_crawl_report.json`

| Domain | Homepage | `robots.txt` | Discovered / Crawled / Succeeded | Total Time | Notable Extracted Signals |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `postman.com` | 200 OK | Found (0 skipped) | 5 / 5 / 5 | 31,652 ms | `info@postman.com`, `info-jp@postman.com`, `help@postman.com`; LinkedIn company + `/in/abhinavasthana`, `/in/ankit-sobti` |
| `supabase.com` | 200 OK | Found (0 skipped) | 5 / 5 / 5 | 29,011 ms | `legal@supabase.com`, `privacy@supabase.com`, `abuse@supabase.com`, `security@supabase.com`, `help-events@supabase.com` |
| `vapi.ai` | 200 OK | Found (0 skipped) | 5 / 5 / 5 | 26,292 ms | `https://www.linkedin.com/company/vapi-ai` |

### Discovered & Visited URLs (Actual Run)
- **`postman.com`**: `/` (12,524 ms), `/company/press-media` (8,161 ms), `/company/about-postman` (8,396 ms), `/company/contact-sales`, `/company/careers`
- **`supabase.com`**: `/` (12,756 ms), `/company` (9,276 ms), `/solutions/innovation-teams` (9,320 ms), `/support` (9,242 ms), `/contact-us` (4,717 ms)
- **`vapi.ai`**: `/` (13,639 ms), `/sales` (3,796 ms), `/pricing` (6,077 ms), `/platform` (6,515 ms), `/customers` (6,808 ms)

No HTTP failures occurred during this 5-page-per-domain live run (`error: null` across all 3 domains).

## 3. Deterministic & Regression Test Results

- `.\.venv\Scripts\python.exe -m pytest -m "not live" -v`: **46 passed, 1 deselected in 14.93s**
  - Preserved all 35 audited Phase 1 tests.
  - Added deterministic tests in `test_crawler_deterministic.py`, `test_crawler_discovery.py`, and `test_crawler_resilience.py` covering: JS hydration, scroll-triggered lazy-loaded content, safe `302` redirects, unsafe `302` SSRF redirect to `169.254.169.254`, private/localhost/DNS-rebinding SSRF blocking, `404` broken links, `403` CAPTCHA detection, `429` rate limits, `1s` request timeouts, URL/UTM deduplication, bounded pagination, and signal extraction.
- `.\.venv\Scripts\python.exe -m ruff check .`: **All checks passed**.

## 4. Remaining Limitations (Expected for Phase 2)

- Full HTML boilerplate removal (Trafilatura) and token-budget optimization are scheduled for **Phase 3**.
- LLM structured extraction (`CompanyIntelligence`), two-sentence overview synthesis, Tavily founder LinkedIn enrichment, and confidence scoring are scheduled for **Phase 4**.
- LangGraph workflow orchestration and SQLite job persistence are scheduled for **Phase 5**.
