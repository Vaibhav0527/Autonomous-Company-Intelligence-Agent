# LeadScope — Phase 3.1 Corrective Implementation Report

## 1. Issues Fixed

1. **Strict Token Budget Enforcement (`backend/app/processing/tokenizer.py`, `backend/app/processing/pipeline.py`, `backend/app/cli.py`)**:
   - `chunk_text_semantically()` now evaluates `estimate_tokens("\n\n".join([*kept, candidate]), model)` at every step so paragraph separators (`\n\n`) are always counted.
   - Added `_split_lines_within_budget()` and `_fit_prefix_by_binary_search()` to handle oversized paragraphs, individual lines, and long unbroken strings while preserving sentence/paragraph boundaries when prior context is already kept.
   - `preprocess_crawled_pages()` now accounts for `<untrusted_website_content url="..." category="...">` wrapper overhead and inter-document `\n\n` separators, performs a final full-context token check, validates `max_input_tokens > 0` (raising `ValueError`, CLI exit code `2`), and reports both `total_estimated_tokens` and `formatted_context_tokens`.
2. **Hidden Content Contamination (`backend/app/processing/cleaner.py`)**:
   - Moved `_strip_non_visible_elements(soup)` (removing `<script>`, `<style>`, `<noscript>`, `<svg>`, `<iframe>`, `<canvas>`, `<template>`, `[hidden]`, `[aria-hidden="true"]`, `display:none`, `visibility:hidden`, `opacity:0`, and hidden parent subtrees) to execute **first**, before any email, LinkedIn, or leadership extraction.
   - Removed the empty-DOM fallback for `seed_mailto_links` and `seed_linkedin_links` in `extract_emails_from_html()` and `extract_linkedin_urls_from_html()` so signals are accepted only when present in the visible post-strip DOM (never reintroduced when visible DOM is empty).
3. **Correct Evidence Classification (`backend/app/processing/cleaner.py`, `backend/app/processing/pipeline.py`)**:
   - Separated LinkedIn URLs into `linkedin_profile_urls` (`/in/`) and `linkedin_company_urls` (`/company/`).
   - Stopped emitting `leadership` `SourceEvidence` from `/company/` URLs or bare `/in/` links; `/company/` URLs now emit `company_profile` evidence, and `leadership` evidence is emitted per verified person+role relationship (supporting multiple leaders on a single page).
   - Updated `_extract_leadership_relationships()` to decompose all testimonial/quote subtrees (`blockquote`, `q`, `.testimonial*`, `.quote*`, `.review*`, `.case-study*`) on a working copy before evaluating any parent container text, preventing `<section>` wrappers from inheriting nested testimonial leadership text.

## 2. Modified & Added Files

- Modified: `backend/app/processing/tokenizer.py`
- Modified: `backend/app/processing/cleaner.py`
- Modified: `backend/app/processing/pipeline.py`
- Modified: `backend/app/cli.py`
- Added: `backend/tests/test_phase3_1_regressions.py`
- Added: `docs/PHASE_03_1_REPORT.md`

## 3. Actual Test Results

- `.\.venv\Scripts\python.exe -m pytest -m "not live" -v`: **71 passed, 1 deselected in 18.42s** (all 63 prior offline tests + 8 Phase 3.1 regression tests in `test_phase3_1_regressions.py`).
- `.\.venv\Scripts\python.exe -m ruff check .`: **All checks passed**.
- `.\.venv\Scripts\python.exe -m pip check`: **No broken requirements found**.

## 4. Live 3-Domain Reprocessing Measurements (`outputs/preprocess_results.json`)

Executed: `.\.venv\Scripts\python.exe main.py --preprocess --domains postman.com supabase.com vapi.ai --max-pages 5 --max-depth 2`

| Domain | Raw HTML Chars | Cleaned Chars | Reduction % | Doc Tokens | Formatted Context Tokens (Budget: 12,000) | Emails | Profile / Company LinkedIn |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `vapi.ai` | 12,722,051 | 10,515 | 99.92% | 2,343 | 2,469 | 0 | 0 / 1 (`vapi-ai`) |
| `supabase.com` | 1,675,662 | 6,258 | 99.63% | 1,456 | 1,586 | 5 | 0 / 0 |
| `postman.com` | 2,636,770 | 20,321 | 99.23% | 4,820 | 4,952 | 3 | 0 / 1 (`postman-platform`) |

Notably, the customer quote on `supabase.com/contact/sales` (`Jakob Stein`) no longer triggers a false-positive leadership boost or leadership snippet.

## 5. Remaining Limitations (Expected Before Phase 4)

- LLM structured extraction (`CompanyIntelligence`), two-sentence overview synthesis, Tavily founder LinkedIn enrichment, and token/cost tracking are scheduled for **Phase 4**.
- Dynamic client-side CSS classes that hide elements via external stylesheets rather than inline `style` or `[hidden]`/`[aria-hidden]` cannot be evaluated from static HTML alone without computed-style inspection.

## 6. Readiness for Phase 4

Strict formatted-context token budgeting, hidden-element isolation, and accurate evidence separation are verified and ready for **Phase 4: LLM Extraction & Tavily Enrichment**.
