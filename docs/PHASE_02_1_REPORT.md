# LeadScope — Phase 2.1 Corrective Implementation Report

## 1. Issues Fixed

1. **Specificity-Aware Page Classification (`backend/app/crawler/discovery.py`)**:
   - Replaced first-match substring matching with segment-positional and token-specificity scoring (`_CATEGORY_TOKEN_WEIGHTS`, `_CATEGORY_BASE_PRIORITY`).
   - Leaf segments carry higher positional weight than parent container segments, and container/plural tokens (`company`, `teams`) score lower when not a standalone root segment.
   - Verified classifications: `/company/contact-sales` → `contact`, `/company/careers` → `careers`, `/company/press-media` → `blog`, `/solutions/innovation-teams` → `product`, `/company/about-postman` → `about`, `/company` → `about`.
2. **Domain Failure Isolation (`backend/app/cli.py`, `backend/app/crawler/playwright_crawler.py`)**:
   - Replaced batch-aborting `normalize_and_deduplicate_domains` in CLI with per-domain `_validate_domains_independently()`, emitting structured `DOMAIN_VALIDATION_ERROR` entries for invalid inputs while continuing valid domains.
   - Wrapped `crawl_domains()` per-domain tasks in exception isolation and `context.close()` / browser teardown in `contextlib.suppress(Exception)` so cleanup failures cannot terminate sibling domains.
3. **Output Persistence & Progress (`backend/app/cli.py`, `backend/app/schemas/domain.py`)**:
   - Defaulted `--crawl-only` output to `outputs/crawl_results.json` while preserving custom `--output`.
   - Added `_atomic_write_json()` (temporary file + `fsync` + `os.replace`) invoked incrementally as each domain completes, alongside `stderr` progress lines.
   - Added `retry_count` on `CrawledPage` and `DomainCrawlResult`, `visible_text_char_count`, `all_discovered_count`, `selected_count`, `crawled_count`, `succeeded_count`, `failed_count`, and separate `all_discovered_urls` vs `selected_urls`.
   - Preserved existing `outputs/phase2_crawl_report.json`.
4. **Redirect & `robots.txt` Safety (`backend/app/crawler/network_safety.py`, `backend/app/crawler/robots.py`, `backend/app/crawler/playwright_crawler.py`)**:
   - Added `safe_http_get()` with `follow_redirects=False` and hop-by-hop `is_safe_url()` validation before requesting each redirect target, plus bounded `max_redirects` (`5`).
   - Applied `safe_http_get()` to both `robots.txt` and `sitemap.xml` retrieval, and bounded Playwright navigation redirect chains in `_route_filter()`.
   - Removed artificial `3.0s` truncation of declared `Crawl-delay` in `robots.py` and added `HostScheduler` (`asyncio.Lock` + monotonic spacing) so concurrent requests respect per-host crawl delays.

## 2. Modified & Added Files

- Modified: `backend/app/crawler/discovery.py`
- Modified: `backend/app/crawler/network_safety.py`
- Modified: `backend/app/crawler/robots.py`
- Modified: `backend/app/crawler/playwright_crawler.py`
- Modified: `backend/app/crawler/__init__.py`
- Modified: `backend/app/schemas/domain.py`
- Modified: `backend/app/cli.py`
- Added: `backend/tests/test_phase2_1_regressions.py`
- Generated: `outputs/crawl_results.json`
- Added: `docs/PHASE_02_1_REPORT.md`

## 3. Actual Test Results

- `.\.venv\Scripts\python.exe -m pytest -m "not live" -v`: **59 passed, 1 deselected in 18.30s** (all 46 prior offline tests + 13 new Phase 2.1 regression tests in `test_phase2_1_regressions.py`).
- `.\.venv\Scripts\python.exe -m ruff check .`: **All checks passed**.
- `.\.venv\Scripts\python.exe -m pip check`: **No broken requirements found**.

## 4. Live Crawl Evidence (`outputs/crawl_results.json`)

Executed: `.\.venv\Scripts\python.exe main.py --crawl-only --domains postman.com supabase.com vapi.ai --max-pages 5 --max-depth 2`

| Domain | Status | `robots.txt` | All Discovered / Selected / Crawled / Succeeded | Elapsed | Selected Page Categories |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `vapi.ai` | 200 OK | Found | 14 / 5 / 5 / 5 | 21,371 ms | `home` (`/`), `contact` (`/sales`), `pricing` (`/pricing`), `product` (`/platform`), `customers` (`/customers`) |
| `postman.com` | 200 OK | Found | 69 / 5 / 5 / 5 | 25,017 ms | `home` (`/`), `about` (`/company/about-postman`), `contact` (`/company/contact-sales`, `/company/contact-us`), `pricing` (`/pricing`) |
| `supabase.com` | 200 OK | Found | 64 / 5 / 5 / 5 | 24,888 ms | `home` (`/`), `about` (`/company`), `contact` (`/support`, `/contact-us`, `/contact/sales`) |

## 5. Remaining Limitations (Expected Before Phase 3)

- Full HTML boilerplate removal (Trafilatura) and token-budget optimization are scheduled for **Phase 3**.
- LLM structured extraction (`CompanyIntelligence`), Tavily founder LinkedIn enrichment, and LangGraph orchestration are scheduled for **Phases 4–5**.

## 6. Phase 3 Readiness

Page classification, per-domain failure isolation, atomic incremental output persistence, redirect/SSRF validation, and `robots.txt` per-host pacing are verified and ready for **Phase 3: Content Cleaning & Token Optimization**.
