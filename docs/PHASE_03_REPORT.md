# LeadScope — Phase 3 Report

## 1. Implemented Functionality

Phase 3 delivers the HTML content preprocessing, deduplication, relevance ranking, and token-budget optimization pipeline:

- **HTML Cleaner & Signal Preservation (`backend/app/processing/cleaner.py`)**:
  - **Pre-stripping preservation**: Extracts `mailto:` links, regex-matched public emails (filtering out image/asset false positives), LinkedIn URLs (`/in/...`, `/company/...`), and leadership/team-member relationships (`CEO`, `Founder`, `CTO`, `VP`, etc.) *before* removing navigation/footer/cookie boilerplate.
  - **Boilerplate removal**: Strips `<script>`, `<style>`, `<noscript>`, `<svg>`, `<iframe>`, `<canvas>`, `<template>`, hidden elements (`display:none`, `visibility:hidden`, `hidden`, `aria-hidden="true"`), cookie/consent banners (`onetrust`, `cookiebot`, `gdpr`, `dialog`), and `<nav>`/`<footer>` chrome.
  - **Trafilatura + BeautifulSoup Fallback**: Uses `trafilatura.extract()` for main editorial prose and falls back cleanly to structured BeautifulSoup extraction (`h1`–`h4`, `p`, `li`, `dt`/`dd`) whenever Trafilatura yields minimal text.
  - **Untrusted Content Hygiene**: Strips control/zero-width characters and marks every `CleanedDocument` with `untrusted_source=True` (never passing raw HTML to the LLM).
- **Model-Aware Tokenization & Semantic Chunking (`backend/app/processing/tokenizer.py`)**:
  - Uses `tiktoken` (`encoding_for_model` for OpenAI models, locally cached `cl100k_base` for approximate estimation on non-OpenAI models) with an offline-safe `char/4` fallback (`approximate_char4`).
  - Explicitly labels `token_count_method` and `token_count_approximate` on every `CleanedDocument` and batch result.
  - `chunk_text_semantically()` enforces `MAX_INPUT_TOKENS` along paragraph, line, and word boundaries without cutting mid-context.
- **Deduplication, Relevance Ranking & Evidence (`backend/app/processing/pipeline.py`)**:
  - Ranks pages by `PageCategory` + extracted contact/leadership signals (`score_document_relevance`), deduplicates repeated boilerplate paragraphs across pages of the same domain, enforces the token budget across ranked documents, and produces `SourceEvidence` records.
  - Provides `format_untrusted_context()` wrapping cleaned documents in `<untrusted_website_content>` delimiters for Phase 4.
- **CLI Inspection Support (`backend/app/cli.py`)**:
  - Added `--preprocess` and `--max-tokens` flags, outputting `outputs/preprocess_results.json` by default.

## 2. Live 3-Domain Preprocessing Measurements (`outputs/preprocess_results.json`)

Executed: `.\.venv\Scripts\python.exe main.py --preprocess --domains postman.com supabase.com vapi.ai --max-pages 5 --max-depth 2`

| Domain | Raw HTML Chars | Cleaned Chars | Reduction % | Est. Tokens (Budget: 12,000) | Token Method | Retained Emails | Retained LinkedIn URLs | Evidence Count |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `vapi.ai` | 12,713,905 | 10,515 | 99.92% | 2,343 | `tiktoken:cl100k_base (approx)` | 0 | `linkedin.com/company/vapi-ai` | 7 |
| `postman.com` | 2,617,279 | 20,321 | 99.22% | 4,820 | `tiktoken:cl100k_base (approx)` | `info@postman.com`, `info-jp@postman.com`, `help@postman.com` | `linkedin.com/company/postman-platform` | 10 |
| `supabase.com` | 1,675,357 | 8,549 | 99.49% | 1,975 | `tiktoken:cl100k_base (approx)` | `legal@supabase.com`, `privacy@supabase.com`, `abuse@supabase.com`, `security@supabase.com`, `help-events@supabase.com` | 0 | 6 |

## 3. Regression & Deterministic Test Results

- `.\.venv\Scripts\python.exe -m pytest -m "not live" -v`: **63 passed, 1 deselected in 21.77s** (including 4 new deterministic HTML fixture tests in `backend/tests/test_processing.py`).
- `.\.venv\Scripts\python.exe -m ruff check .`: **All checks passed**.
- `.\.venv\Scripts\python.exe -m pip check`: **No broken requirements found**.

## 4. Remaining Limitations (Expected Before Phase 4)

- LLM structured extraction (`CompanyIntelligence`), two-sentence overview synthesis, Tavily founder LinkedIn enrichment, and token/cost accounting are scheduled for **Phase 4**.
- Note: When `postman.com` was crawled with `--max-pages 5`, `/company/press-media/` (which held founder `/in/` LinkedIn links) ranked below `/company/about-postman/`, `/company/contact-sales/`, `/company/contact-us/`, and `/pricing/` — Phase 4's Tavily enrichment will also handle missing founder LinkedIn profiles when not on the top-N crawled pages.

## 5. Readiness for Phase 4

All crawled pages are now cleanly reduced by >99%, deduplicated, relevance-ranked, token-budgeted, and wrapped as untrusted content with source citations, ready for **Phase 4: LLM Extraction & Tavily Enrichment**.
