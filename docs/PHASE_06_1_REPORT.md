# LeadScope — Phase 6.1 Corrective Implementation Report

**Date:** 2026-12-28  
**Phase:** 6.1 (Timeout Root-Cause Resolution, Non-Blocking Event Loop, Retry State & SSE Lifecycle, Structured Errors, Analytics Reconciliation)  
**Baseline DB (Preserved):** `outputs/phase6_verify.db`  
**Phase 6.1 Verification DB:** `outputs/phase6_1_verify.db`

---

## 1. Root Causes & Corrections

### 1.1 Research Timeout Handling & Event-Loop Unblocking
- **Root Cause (from `outputs/phase6_verify.db` traces):**
  1. `preprocess_crawled_pages()` (CPU-bound BeautifulSoup4 + Trafilatura across 8–10 pages, taking `1.6s–4.7s` per domain) ran synchronously on the FastAPI asyncio event loop, stalling concurrent tasks and timers.
  2. `GeminiLLMClient` and `GroqLLMClient` had no per-request HTTP timeout (`HttpOptions(timeout=...)` / `timeout=...`) or `asyncio.wait_for` bound, so a single stalled provider call hung for `58s–69s` until the `120s` domain budget expired—killing `postman.com` on round 1 and killing round-2 extraction + Tavily on `supabase.com` and `vapi.ai`.
- **Corrections:**
  - [`backend/app/core/config.py`](file:///d:/myproject/SoftwareBrio_assisment/backend/app/core/config.py): Added separate configurable `DOMAIN_RESEARCH_TIMEOUT` (`120s`), `LLM_REQUEST_TIMEOUT` (`30s`), and `SEARCH_REQUEST_TIMEOUT` (`15s`).
  - [`backend/app/intelligence/llm_client.py`](file:///d:/myproject/SoftwareBrio_assisment/backend/app/intelligence/llm_client.py): Configured `HttpOptions(timeout=...)` on `genai.Client`, `timeout=...` on `AsyncGroq`, and `asyncio.wait_for(..., timeout=self._request_timeout)` per provider attempt, classifying `TimeoutError` as transient while respecting `LLMRequestBudget`.
  - [`backend/app/intelligence/tavily_search.py`](file:///d:/myproject/SoftwareBrio_assisment/backend/app/intelligence/tavily_search.py): Added `timeout_s` (`SEARCH_REQUEST_TIMEOUT`) with `asyncio.wait_for` around `TavilyClient.search`.
  - [`backend/app/agents/research_graph.py`](file:///d:/myproject/SoftwareBrio_assisment/backend/app/agents/research_graph.py): Moved `preprocess_crawled_pages` to `await asyncio.to_thread(...)`; enforced `min(self._llm_timeout_s, _remaining_timeout(state))` on LLM calls and `min(self._search_timeout_s, _remaining_timeout(state))` on Tavily calls; preserved round-1 intelligence with explicit partial-enrichment warnings when secondary extraction or Tavily times out.

### 1.2 Structured Error Handling
- **Root Cause:** `_node_extract` caught `TimeoutError` without setting `error`, so `postman.com` finalized with `status="failed"` and `error=null`.
- **Correction:** `_node_extract` now emits `StructuredError(error_code="LLM_TIMEOUT", stage="extract", domain=..., retryable=True)` when round-1 extraction times out, and `_node_finalize` guarantees a non-null `StructuredError` (`EXTRACTION_FAILED`) whenever `status == DomainStatus.FAILED`.

### 1.3 Retry State Correction & SSE Attempt Lifecycle
- **Root Cause:** `retry_failed_domains()` left `completed_domains`, `JOB_CANCELLED`, `completed_at`, and failed domain statuses stale, and emitted `job_started` twice (once in `retry_failed_domains` and once in `_execute_job`). SSE streams could also close prematurely on terminal events from a prior attempt.
- **Corrections:**
  - [`backend/app/database/models.py`](file:///d:/myproject/SoftwareBrio_assisment/backend/app/database/models.py) & [`backend/app/database/session.py`](file:///d:/myproject/SoftwareBrio_assisment/backend/app/database/session.py): Added `current_attempt` and `retry_count` on `research_jobs`, and `attempt_number` on `company_results` and `agent_events` (with safe `ALTER TABLE` migration).
  - [`backend/app/database/repository.py`](file:///d:/myproject/SoftwareBrio_assisment/backend/app/database/repository.py): Added atomic `prepare_retry()` resetting retried domains to `pending`, clearing stale errors/`completed_at`, recalculating `completed_domains` from preserved `completed` domains, and preserving cumulative token usage/costs across attempts.
  - [`backend/app/services/job_manager.py`](file:///d:/myproject/SoftwareBrio_assisment/backend/app/services/job_manager.py) & [`backend/app/services/event_bus.py`](file:///d:/myproject/SoftwareBrio_assisment/backend/app/services/event_bus.py): Emits `job_queued` on retry and exactly one `job_started` when execution begins, tagged with `attempt_number`.
  - [`backend/app/api/routes/research.py`](file:///d:/myproject/SoftwareBrio_assisment/backend/app/api/routes/research.py), [`frontend/src/types/intelligence.ts`](file:///d:/myproject/SoftwareBrio_assisment/frontend/src/types/intelligence.ts), & [`frontend/src/services/sse.ts`](file:///d:/myproject/SoftwareBrio_assisment/frontend/src/services/sse.ts): SSE stream and frontend `connectResearchEvents` ignore terminal events from older `attempt_number`s.

### 1.4 Analytics & Proxy Isolation
- [`backend/app/database/repository.py`](file:///d:/myproject/SoftwareBrio_assisment/backend/app/database/repository.py) & [`backend/app/schemas/api.py`](file:///d:/myproject/SoftwareBrio_assisment/backend/app/schemas/api.py): Extended `AnalyticsResponse` to distinguish `successful_domains`, `failed_domains`, `cancelled_domains`, `interrupted_jobs`, `partial_enrichment_domains`, and `retried_executions` without double-counting retried domains.
- [`backend/app/crawler/network_safety.py`](file:///d:/myproject/SoftwareBrio_assisment/backend/app/crawler/network_safety.py): Set `trust_env=not allow_localhost` on `httpx.AsyncClient` so local HTTP fixture tests bypass system proxy settings without weakening production network safety.

---

## 2. Before / After Live E2E Comparison

| Metric | Phase 6 (`outputs/phase6_verify.db`) | Phase 6.1 (`outputs/phase6_1_verify.db`) |
| --- | --- | --- |
| **Job Status** | `partial_failure` (`2/3` completed) | `completed` (`3/3` completed) |
| **postman.com** | `failed` (`120,010ms`, `error=null`) | `completed` (`60,735ms`, `conf=0.79`, `2` LinkedIn URLs via Tavily) |
| **supabase.com** | `completed` (`120,002ms`, round-2 LLM timeout, `0` search) | `completed` (`74,920ms`, `conf=0.72`, `2` LLM reqs, `1` search) |
| **vapi.ai** | `completed` (`120,009ms`, round-2 LLM timeout, `0` search) | `completed` (`81,667ms`, `conf=0.72`, `2` LLM reqs, `1` search) |
| **Average Duration** | `120,007.0 ms` | `72,440.67 ms` (`-39.6%`) |
| **SSE Events Streamed** | `39` events | `49` events |
| **Total Tokens / Cost** | `14,198` tokens (`$0.0054914`) | `40,098` tokens (`$0.0156726`, `5` LLM + `5` Tavily) |

---

## 3. Endpoint Verification Matrix

| Endpoint | Method | Verified Behavior (Offline + Live E2E) | Status |
| --- | --- | --- | --- |
| `/api/health` | `GET` | SQLite connectivity, provider booleans, secret-free | **PASS** |
| `/api/config/status` | `GET` | Limits (`DOMAIN_RESEARCH_TIMEOUT`, `LLM_REQUEST_TIMEOUT`, `SEARCH_REQUEST_TIMEOUT`), Chromium & provider readiness | **PASS** |
| `/api/research` | `POST` | `202 Accepted`, domain normalization/dedup, `409` duplicate active job, `422` validation | **PASS** |
| `/api/research/{job_id}` | `GET` | `current_attempt`, `retry_count`, cleared stale errors/timestamps on retry, `404` on unknown ID | **PASS** |
| `/api/research/{job_id}/results` | `GET` | Per-domain `result_id`, cumulative usage, structured errors & warnings | **PASS** |
| `/api/research/{job_id}/events` | `GET` | 49 live SSE events, `attempt_number`, `Last-Event-ID` replay, no duplicate `job_started` | **PASS** |
| `/api/research/{job_id}/cancel` | `POST` | Cancels active job, preserves completed domains, emits `job_cancelled` | **PASS** |
| `/api/research/{job_id}/retry` | `POST` | Atomic `prepare_retry`, resets failed domains only, increments attempt | **PASS** |
| `/api/research/{job_id}/export/json` | `GET` | UTF-8 JSON download (`37,647` bytes live) | **PASS** |
| `/api/research/{job_id}/export/csv` | `GET` | Formula-safe UTF-8 CSV download (`3,109` bytes live) | **PASS** |
| `/api/history` & `/api/history/{job_id}` | `GET` | Pagination, domain/status/date filtering, sorting, persisted across server restart | **PASS** |
| `/api/companies/{result_id}` | `GET` | Stored company intelligence, leadership, emails, sources, trace, warnings | **PASS** |
| `/api/analytics` | `GET` | Distinguishes `successful_domains`, `failed_domains`, `cancelled_domains`, `interrupted_jobs`, `partial_enrichment_domains`, `retried_executions` | **PASS** |

---

## 4. Automated Test & Build Results

- `.\.venv\Scripts\python.exe -m pytest backend/tests/test_phase6_api_and_persistence.py -q`: **`4 passed`** (`5.88s`)
- `.\.venv\Scripts\python.exe -m pytest backend/tests/test_phase6_sse_and_budgets.py -q`: **`3 passed`** (`2.15s`)
- `.\.venv\Scripts\python.exe -m pytest backend/tests/test_phase6_1_regressions.py -q`: **`5 passed`** (`6.51s`)
- `.\.venv\Scripts\python.exe -m ruff check .`: **`All checks passed!`**
- `.\.venv\Scripts\python.exe -m pytest -m "not live" -q`: **`119 passed, 1 deselected, 1 warning in 28.09s`**
- `.\.venv\Scripts\python.exe -m pip check`: **`No broken requirements found.`**
- Frontend (`frontend/`): `npm run lint`, `npx tsc --noEmit`, `npm run build` (`vite build`) all exited **`0`** (`dist/assets/index-CPCum7CI.js 144.88 kB`, `built in 2.85s`).

---

## 4. Remaining Limitations & Phase 7 Readiness

- **Tavily Search Cost:** `estimated_search_cost_usd` remains `null` when `search_requests > 0` because Tavily does not return per-request USD cost and no unit search price is configured (and `0.0` when `search_requests == 0`).
- **Single-Process Execution:** `ResearchJobManager` runs background `asyncio.Task`s inside a single `uvicorn` worker (`--workers 1`), with startup `recover_interrupted_jobs()` protecting against mid-run restarts.
- **Phase 7 Readiness:** Ready for Phase 7 (React editorial research dashboard).
