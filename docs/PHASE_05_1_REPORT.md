# LeadScope — Phase 5.1 Corrective Implementation Report

**Date:** 2026-12-28  
**Phase:** 5.1 (Corrective Improvements on LangGraph Agent, Affiliation Verification, Tavily Identity Matching, Pricing & Budgets)  
**Baseline Archive:** [`outputs/output_phase5.json`](file:///d:/myproject/SoftwareBrio_assisment/outputs/output_phase5.json)  
**Current Live Output:** [`output.json`](file:///d:/myproject/SoftwareBrio_assisment/output.json)

---

## 1. Issues Fixed

### 1.1 Leadership Affiliation Regression
- **Root Cause:** On `supabase.com`, external investors and founders of other companies (e.g., `Guillermo Rauch - Vercel Founder`, `Jason Warner - GitHub CTO`, `Chris Nguyen - LogDNA Founder`, `Ankit Jain - Infinitus Founder`, `Ben Tossell - Makerpad Founder`) appeared in an "Individual Investors" section on `/company` and were accepted because the page category was `ABOUT`/`TEAM` and section headings were stripped during Trafilatura cleaning.
- **Fixes:**
  - [`backend/app/processing/cleaner.py`](file:///d:/myproject/SoftwareBrio_assisment/backend/app/processing/cleaner.py): Preserved `## <heading>` section markers on `h1`–`h4` headings in Trafilatura output so section boundaries remain visible to downstream verification.
  - [`backend/app/intelligence/extractor.py`](file:///d:/myproject/SoftwareBrio_assisment/backend/app/intelligence/extractor.py):
    - Expanded `_NON_LEADERSHIP_HEADING_RE` to recognize `individual|angel|featured` investors, `backers`, `advisors`, `partners`, `customers`, and `portfolio` sections.
    - Added `_role_belongs_to_other_org()` to reject roles explicitly belonging to another organization when that organization does not match the target company/domain.
    - Updated `_has_company_affiliation()` so appearance on an `ABOUT`/`TEAM` page alone is no longer sufficient without a verified role or explicit `leadership:` card context.
    - No target company names or individual names are hardcoded.

### 1.2 Tavily Identity Verification
- **Root Cause:** `_score_search_candidate()` previously checked snippet text loosely, allowing a LinkedIn profile belonging to one person (e.g., Bob Patel) to be accepted for another person (e.g., Alice Wong) when the search snippet mentioned interviewing Alice Wong.
- **Fixes:**
  - [`backend/app/intelligence/tavily_search.py`](file:///d:/myproject/SoftwareBrio_assisment/backend/app/intelligence/tavily_search.py): Updated `_score_search_candidate()` to require all normalized name tokens of the target person in the LinkedIn profile `title`'s owner segment (before `-` or `|`) and to verify alphabetic URL slug consistency against the target name. Incidental snippet mentions and mismatched profile titles/slugs are rejected.

### 1.3 Model Pricing & Cost Tracking
- **Root Cause:** `gemini-3.5-flash-lite` was absent from `_MODEL_PRICING_PER_1M`, causing `estimated_cost_usd` and `pricing_source` to be `null` in live runs. Zero-usage vs. unknown-pricing states were also not cleanly separated.
- **Fixes:**
  - [`backend/app/intelligence/llm_client.py`](file:///d:/myproject/SoftwareBrio_assisment/backend/app/intelligence/llm_client.py):
    - Added `"gemini-3.5-flash-lite": (0.30, 2.50)` (`$0.30` input / `$2.50` output per 1M tokens), verified against official Google Gemini API pricing (`https://ai.google.dev/gemini-api/docs/pricing`, checked `2026-12-28`).
    - Updated `PRICING_TABLE_SOURCE` with source URLs and check date (`2026-12-28`).
    - Updated `estimate_cost_usd()` to return `0.0` when `prompt_tokens == 0 and completion_tokens == 0` for a priced model, and `None` only when model pricing is genuinely unknown; rounded per-request/per-domain costs to 8 decimal places.
  - [`backend/app/schemas/common.py`](file:///d:/myproject/SoftwareBrio_assisment/backend/app/schemas/common.py): Added `currency: str = Field(default="USD")` to `TokenUsage`.
  - [`backend/app/intelligence/tavily_search.py`](file:///d:/myproject/SoftwareBrio_assisment/backend/app/intelligence/tavily_search.py): Returns `0.0` for `estimated_search_cost_usd` when `search_requests == 0`, while keeping `None` when `search_requests > 0` without a configured unit cost.

### 1.4 Strict Execution Budgets
- **Root Cause:** The default `max_steps=10` budget was exceeded by `vapi.ai` in Phase 5 (recording `12` steps) because `evaluate_completeness` did not account for `finalize` or multi-step `crawl_more` loops, and `crawl_pages` did not enforce `MAX_CRAWL_DEPTH` or `timeout_budget_s` across nodes.
- **Fixes:**
  - [`backend/app/core/config.py`](file:///d:/myproject/SoftwareBrio_assisment/backend/app/core/config.py): Added `MAX_LLM_REQUESTS_PER_DOMAIN` (default `3`, range `1..10`) and `MAX_SEARCH_REQUESTS_PER_DOMAIN` (default `5`, range `0..20`).
  - [`backend/app/agents/research_graph.py`](file:///d:/myproject/SoftwareBrio_assisment/backend/app/agents/research_graph.py):
    - Reserved `finalize` in `_budget_exhausted()` (`step_count + 1 >= max_steps`) and checked remaining step headroom before routing to `crawl_more` (`step_count + 6 <= max_steps`) or `tavily_enrich` (`step_count + 2 <= max_steps`).
    - Enforced `max_llm_requests`, `max_search_requests`, and `MAX_CRAWL_DEPTH`.
    - Wrapped async crawl/search/LLM work with `asyncio.wait_for(..., timeout=_remaining_timeout(state))` so timeout exhaustion preserves partial results and terminates cleanly via `finalize`.

### 1.5 Confidence Calibration
- **Root Cause:** `vapi.ai` received `0.85` confidence in Phase 5 despite having no verified leadership or personal LinkedIn profiles.
- **Fixes:**
  - [`backend/app/intelligence/confidence.py`](file:///d:/myproject/SoftwareBrio_assisment/backend/app/intelligence/confidence.py): Capped confidence at `0.72` when `not intelligence.leadership and not has_grounded_linkedin` (`0.65` when `not has_grounded_emails`), and `0.85` when `intelligence.leadership and not has_grounded_linkedin`.

### 1.6 Configuration Hygiene
- **Fixes:**
  - Restored [`.env.example`](file:///d:/myproject/SoftwareBrio_assisment/.env.example) with safe empty API key placeholders and `LLM_MODEL=gemini-3.5-flash-lite` (plus `MAX_CRAWL_DEPTH=2`, `RESPECT_ROBOTS_TXT=true`, `MAX_LLM_REQUESTS_PER_DOMAIN`, `MAX_SEARCH_REQUESTS_PER_DOMAIN`).
  - Existing `.env` credentials were never exposed, overwritten, or committed, and `.env` remains ignored by `.gitignore`.

---

## 2. Modified & Added Files

- [`backend/app/core/config.py`](file:///d:/myproject/SoftwareBrio_assisment/backend/app/core/config.py)
- [`backend/app/schemas/common.py`](file:///d:/myproject/SoftwareBrio_assisment/backend/app/schemas/common.py)
- [`backend/app/processing/cleaner.py`](file:///d:/myproject/SoftwareBrio_assisment/backend/app/processing/cleaner.py)
- [`backend/app/intelligence/extractor.py`](file:///d:/myproject/SoftwareBrio_assisment/backend/app/intelligence/extractor.py)
- [`backend/app/intelligence/llm_client.py`](file:///d:/myproject/SoftwareBrio_assisment/backend/app/intelligence/llm_client.py)
- [`backend/app/intelligence/tavily_search.py`](file:///d:/myproject/SoftwareBrio_assisment/backend/app/intelligence/tavily_search.py)
- [`backend/app/intelligence/confidence.py`](file:///d:/myproject/SoftwareBrio_assisment/backend/app/intelligence/confidence.py)
- [`backend/app/agents/research_graph.py`](file:///d:/myproject/SoftwareBrio_assisment/backend/app/agents/research_graph.py)
- [`.env.example`](file:///d:/myproject/SoftwareBrio_assisment/.env.example)
- [`backend/tests/test_phase5_1_regressions.py`](file:///d:/myproject/SoftwareBrio_assisment/backend/tests/test_phase5_1_regressions.py) (4 new regression tests)
- [`outputs/output_phase5.json`](file:///d:/myproject/SoftwareBrio_assisment/outputs/output_phase5.json) (archived Phase 5 baseline)
- [`output.json`](file:///d:/myproject/SoftwareBrio_assisment/output.json) (regenerated live output)

---

## 3. Verification Results (Offline Checks)

All offline verification commands ran after the final code edit:

- **Ruff (`.\.venv\Scripts\python.exe -m ruff check .`):** `All checks passed!` (exit code `0`)
- **Pytest (`.\.venv\Scripts\python.exe -m pytest -m "not live" -q`):** `96 passed, 1 deselected, 1 warning in 21.07s` (exit code `0`; 92 existing offline tests + 4 new Phase 5.1 regression tests; 1 `live`-marked test deselected)
- **Dependency check (`.\.venv\Scripts\python.exe -m pip check`):** `No broken requirements found.` (exit code `0`)

---

## 4. Live Three-Domain Pipeline Results (Before vs. After)

Command executed (`BypassSandbox: true`, PowerShell):
```powershell
$env:LLM_MODEL="gemini-3.5-flash-lite"; .\.venv\Scripts\python.exe main.py --domains postman.com supabase.com vapi.ai --output output.json
```
Execution duration: `1m6s`, exit code `0`.

| Domain | Metric | Phase 5 Baseline (`outputs/output_phase5.json`) | Phase 5.1 Live (`output.json`) |
| --- | --- | --- | --- |
| **postman.com** | Status / Steps / Pages | `completed` / `7` steps / `8` pages | `completed` / `7` steps / `8` pages |
| | Leadership | `Abhinav Asthana` (`CEO and co-founder`), `Ankit Sobti`, `Abhijit Kane` | `Abhinav Asthana` (`CEO and co-founder`), `Ankit Sobti`, `Abhijit Kane` |
| | Emails | `info@postman.com`, `info-jp@postman.com`, `help@postman.com` | `info@postman.com`, `info-jp@postman.com`, `help@postman.com` |
| | Confidence | `0.8` | `0.8` |
| | Tokens / Cost | `9,494` (`1` LLM req) / `null` | `9,862` (`9,357` in + `505` out, `1` LLM req) / `$0.00407` |
| **supabase.com** | Status / Steps / Pages | `completed` / `7` steps / `8` pages | `completed` / `7` steps / `8` pages |
| | Leadership | 5 external investors + `Tracy Lane` (`6` false/unwanted entries) | `[]` (all external investors/orgs excluded) |
| | Emails | `legal@`, `privacy@`, `abuse@`, `security@`, `help-events@supabase.com` | `legal@`, `privacy@`, `abuse@`, `security@`, `help-events@supabase.com` |
| | Confidence | `0.61` | `0.72` |
| | Tokens / Cost | `10,066` (`1` LLM req) / `null` | `9,595` (`9,299` in + `296` out, `1` LLM req) / `$0.00353` |
| **vapi.ai** | Status / Steps / Pages | `completed` / `12` steps (exceeded 10) / `10` pages | `completed` / `7` steps (within 10) / `8` pages |
| | Leadership | `[]` | `[]` |
| | Emails | `support@vapi.ai` | `support@vapi.ai` |
| | Confidence | `0.85` | `0.72` |
| | Tokens / Cost | `10,124` (`2` LLM reqs) / `null` | `4,604` (`4,350` in + `254` out, `1` LLM req) / `$0.00194` |
| **Aggregate** | Total Tokens / Requests | `29,684` (`4` LLM, `0` search) | `24,061` (`23,006` in + `1,055` out, `3` LLM, `0` search) |
| | Total Estimated Cost | `null` (`pricing_source: null`) | `$0.00954` (`currency: "USD"`, `estimated_search_cost_usd: null`) |

---

## 5. Remaining Limitations & Phase 6 Readiness

- **Live Tavily Execution:** `TAVILY_API_KEY` is not configured in `.env`, so live external LinkedIn enrichment was gracefully skipped (`search_requests: 0`) during the live run. Tavily identity matching, company/role validation, and cost accounting are verified by deterministic unit tests in `test_phase5_1_regressions.py` and `test_phase5_agent.py`.
- **`.env` Default Model:** The local `.env` file still contains `LLM_MODEL=gemini-2.5-flash` (which was left untouched per safety rules). Live runs on keys without `gemini-2.5-flash` access should override `LLM_MODEL=gemini-3.5-flash-lite` or update `.env` locally.
- **Phase 6 Readiness:** Ready for Phase 6 (FastAPI API layer, persistent SQLite job tracking, and SSE/polling job endpoints). All 96 offline tests, Ruff checks, `pip check`, and the live three-domain pipeline pass cleanly.
