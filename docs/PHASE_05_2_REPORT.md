# LeadScope — Phase 5.2 Targeted Corrections Report

**Date:** 2026-12-28  
**Phase:** 5.2 (Circular Import Removal, Exact Step Budgets, Research Limits, Tavily Founder Discovery, Unrounded Cost Accounting)  
**Baseline Archive:** [`outputs/output_phase5_1.json`](file:///d:/myproject/SoftwareBrio_assisment/outputs/output_phase5_1.json)  
**Current Live Output:** [`output.json`](file:///d:/myproject/SoftwareBrio_assisment/output.json)

---

## 1. Issues Fixed

### 1.1 Circular Import Eliminated
- **Root Cause:** Importing [`backend/app/intelligence/__init__.py`](file:///d:/myproject/SoftwareBrio_assisment/backend/app/intelligence/__init__.py) eagerly imported [`backend/app/intelligence/service.py`](file:///d:/myproject/SoftwareBrio_assisment/backend/app/intelligence/service.py), which imported `AdaptiveResearchWorkflow` from [`backend/app/agents/research_graph.py`](file:///d:/myproject/SoftwareBrio_assisment/backend/app/agents/research_graph.py), creating `research_graph -> intelligence.__init__ -> service -> research_graph` whenever `test_phase5_agent_and_tavily.py` or `research_graph.py` was imported first.
- **Fix:** Removed the eager `service` import from [`backend/app/intelligence/__init__.py`](file:///d:/myproject/SoftwareBrio_assisment/backend/app/intelligence/__init__.py) so `intelligence.__init__` only exports intelligence primitives (`confidence`, `extractor`, `llm_client`, `tavily_search`), while orchestration remains cleanly in `backend.app.intelligence.service`.

### 1.2 Exact Adaptive Step Budget (`MAX_AGENT_STEPS = 15`)
- **Root Cause:** `AdaptiveResearchWorkflow._node_evaluate()` checked `step_count + 6 <= max_steps` and `step_count + 2 <= max_steps` without accounting for the step consumed by `evaluate_completeness` itself, causing `max_steps=12` to execute `13` steps, while the old default `10` stopped at `7` steps without adaptive round 2.
- **Fixes:**
  - [`backend/app/core/config.py`](file:///d:/myproject/SoftwareBrio_assisment/backend/app/core/config.py): Added `MAX_AGENT_STEPS: int = Field(default=15, ge=7, le=50)` (included in `redacted_summary()`).
  - [`backend/app/agents/research_graph.py`](file:///d:/myproject/SoftwareBrio_assisment/backend/app/agents/research_graph.py):
    - Defaulted `max_steps` to `settings.MAX_AGENT_STEPS` (`15`).
    - Corrected step accounting in `_node_evaluate()` (`step_count + 7 <= max_steps` for `crawl_more`, `step_count + 3 <= max_steps` for `tavily_enrich`, and `step_count + 2 > max_steps` for forced `finalize`).
    - Added `_budget_router` conditional edges after `select_pages`, `crawl_pages`, `preprocess_content`, and `extract_intelligence` so even small budgets or mid-round timeouts jump straight to `finalize` without ever exceeding `max_steps`.

### 1.3 Research Limits, Deadlines & Retry Accounting
- **Fixes:**
  - **Enforced `max_depth`:** [`backend/app/intelligence/service.py`](file:///d:/myproject/SoftwareBrio_assisment/backend/app/intelligence/service.py) now passes `max_depth` to `AdaptiveResearchWorkflow(..., max_depth=max_depth)`, and `_node_evaluate()` checks `state["crawl_round"] < self._max_depth`.
  - **Overall Deadlines:** Wrapped `discover_homepage` (`fetch_robots_policy`, `fetch_page`, `_fetch_sitemap`) and `enrich_linkedin` (`discover_leadership_via_tavily`, `enrich_missing_linkedin_profiles`) in `asyncio.wait_for(..., timeout=_remaining_timeout(state))`, matching `crawl_pages` and `extract_intelligence`.
  - **Retry & Duplicate-Call Accounting:** `GeminiLLMClient` and `GroqLLMClient` in [`backend/app/intelligence/llm_client.py`](file:///d:/myproject/SoftwareBrio_assisment/backend/app/intelligence/llm_client.py) now report `llm_requests = attempt + 1`; [`backend/app/intelligence/extractor.py`](file:///d:/myproject/SoftwareBrio_assisment/backend/app/intelligence/extractor.py) accepts `max_requests` to cap JSON repair retries within remaining budget; `AdaptiveResearchWorkflow._node_extract()` tracks `last_preprocessed_signature` to skip duplicate LLM calls when no new cleaned content was added.
  - **Trace Stop Reasons:** `_node_evaluate()` and timeout/skip paths record explicit `stop_reason` values (`all_fields_satisfied`, `max_crawl_depth`, `max_steps_budget`, `max_llm_requests`, `no_uncrawled_targets`, `timeout_budget`).

### 1.4 External Search (Missing Founder Discovery + Profile Verification)
- **Fixes:**
  - [`backend/app/intelligence/tavily_search.py`](file:///d:/myproject/SoftwareBrio_assisment/backend/app/intelligence/tavily_search.py): Added `discover_leadership_via_tavily()` for domains where `leadership` is initially empty, requiring a canonical `/in/` URL, plausible person name in the profile owner segment, slug consistency, target company affiliation, and leadership/founder role while rejecting investors, advisors, customers, and executives of other organizations.
  - [`backend/app/agents/research_graph.py`](file:///d:/myproject/SoftwareBrio_assisment/backend/app/agents/research_graph.py): Updated `_node_evaluate()` and `_node_enrich_linkedin()` to run founder discovery when `leadership` is empty and profile enrichment when `linkedin_url` is missing.

### 1.5 Configuration Alignment & Unrounded Cost Accounting
- **Fixes:**
  - Aligned `.env`, [`.env.example`](file:///d:/myproject/SoftwareBrio_assisment/.env.example), and [`backend/app/core/config.py`](file:///d:/myproject/SoftwareBrio_assisment/backend/app/core/config.py) on `LLM_MODEL=gemini-3.5-flash-lite` and `MAX_AGENT_STEPS=15`, preserving all existing API credentials.
  - Added `estimate_cost_usd_exact()` in [`backend/app/intelligence/llm_client.py`](file:///d:/myproject/SoftwareBrio_assisment/backend/app/intelligence/llm_client.py) and updated `_sum_token_usage()`, `_merge_usage()`, and `_aggregate_job_tokens()` to sum unrounded intermediate costs before rounding once at the boundary, reporting `0.0` search cost when `search_requests == 0` and `None` when `search_requests > 0` without configured pricing.

---

## 2. Verification Results

### 2.1 Fresh-Process Import Checks
Executed in 4 separate fresh Python processes (`exit code 0`):
- `AdaptiveResearchWorkflow` (`backend.app.agents.research_graph`): `graph ok`
- `run_research_job` (`backend.app.intelligence.service`): `service ok`
- `main` (`backend.app.cli`): `cli ok`
- `create_app` (`backend.app.api.app`): `app ok`

### 2.2 Independent Phase 5 Test Modules, Full Suite, Ruff & `pip check`
- `.\.venv\Scripts\python.exe -m pytest backend/tests/test_phase5_agent_and_tavily.py -q`: **`4 passed`** in `3.28s`
- `.\.venv\Scripts\python.exe -m pytest backend/tests/test_phase5_1_regressions.py -q`: **`4 passed`** in `3.86s`
- `.\.venv\Scripts\python.exe -m pytest backend/tests/test_phase5_2_regressions.py -q`: **`11 passed`** in `5.81s` (parametrizes budgets `7, 10, 11, 12, 13, 15`, `max_depth=1`, `timeout_budget_s`, Tavily founder discovery, and unrounded cost aggregation)
- `.\.venv\Scripts\python.exe -m ruff check .`: **`All checks passed!`**
- `.\.venv\Scripts\python.exe -m pytest -m "not live" -q`: **`107 passed, 1 deselected, 1 warning in 27.78s`**
- `.\.venv\Scripts\python.exe -m pip check`: **`No broken requirements found.`**

---

## 3. Live Gemini + Tavily Execution (`output.json` vs `outputs/output_phase5_1.json`)

Command executed (`BypassSandbox: true`):
```powershell
.\.venv\Scripts\python.exe main.py --domains postman.com supabase.com vapi.ai --output output.json
```
Duration: `1m38s`, exit code `0`.

| Domain | Metric | Phase 5.1 (`outputs/output_phase5_1.json`) | Phase 5.2 Live (`output.json`) |
| --- | --- | --- | --- |
| **postman.com** | Status / Steps / Pages | `completed` / `7` / `8` | `completed` / `8` / `8` |
| | Leadership & LinkedIn | `Abhinav Asthana` (`None`), `Ankit Sobti` (`None`), `Abhijit Kane` (`None`) | `Abhinav Asthana` (`https://www.linkedin.com/in/abhinavasthana`), `Ankit Sobti` (`https://www.linkedin.com/in/ankit-sobti`), `Abhijit Kane` (`None`) |
| | Confidence | `0.8` | `1.0` |
| | Tokens / Requests / Cost | `9,862` / `1` LLM, `0` search / `$0.00407` | `9,849` / `1` LLM, `3` search / `$0.0040371` |
| **vapi.ai** | Status / Steps / Pages | `completed` / `7` / `8` | `completed` / `13` (adaptive round 2 + Tavily) / `10` |
| | Leadership | `[]` | `[]` (strictly rejected unverified/external profiles) |
| | Confidence | `0.72` | `0.72` |
| | Tokens / Requests / Cost | `4,604` / `1` LLM, `0` search / `$0.00194` | `10,261` / `2` LLM, `1` search / `$0.0042927` |
| **supabase.com** | Status / Steps / Pages | `completed` / `7` / `8` | `completed` / `13` (adaptive round 2 + Tavily) / `10` |
| | Leadership | `[]` | `[]` (strictly rejected investors/external profiles) |
| | Confidence | `0.72` | `0.72` |
| | Tokens / Requests / Cost | `9,595` / `1` LLM, `0` search / `$0.00353` | `19,930` / `2` LLM, `1` search / `$0.0073034` |
| **Aggregate** | Tokens / Requests | `24,061` (`3` LLM, `0` search) | `40,040` (`38,394` in + `1,646` out; `5` LLM, `5` search) |
| | Estimated Cost | `$0.00954` (`search: null`) | `$0.0156332` (`search: null`, `currency: "USD"`) |

---

## 4. Remaining Limitations

- **Live Tavily Discovery Yield:** For `supabase.com` and `vapi.ai`, Tavily ran 1 founder-discovery query each (`search_requests: 1`) and returned 0 candidates that passed strict company-affiliation + owner-name + non-investor checks, so `leadership` remained `[]` rather than risking false positives.
- **Tavily Search Cost:** Because Tavily does not return per-request USD cost in search responses and no unit search price is configured, `estimated_search_cost_usd` remains `null` when `search_requests > 0` (and `0.0` when `search_requests == 0`).
- **Phase 6 Readiness:** Ready for Phase 6 (FastAPI endpoints, SQLite job persistence, and SSE/polling job tracking).
