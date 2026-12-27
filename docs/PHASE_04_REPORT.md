# LeadScope — Phase 4 Report

## 1. Implemented Functionality

Phase 4 delivers the provider-independent LLM structured extraction service, deterministic evidence grounding, transparent confidence scoring, and full end-to-end CLI workflow:

- **Provider-Independent LLM Service (`backend/app/intelligence/llm_client.py`)**:
  - `GeminiLLMClient` (primary, using the official `google-genai` SDK with JSON `response_mime_type="application/json"`).
  - `GroqLLMClient` (configurable secondary provider using `groq.AsyncGroq` with `response_format={"type": "json_object"}`).
  - `create_llm_client()` factory validates configured credentials and raises `ConfigurationError` (`MISSING_API_CREDENTIALS`) without breaking startup or fabricating output when keys are absent.
  - Captures actual provider `prompt_tokens`, `completion_tokens`, `total_tokens`, and computes `estimated_cost_usd` for known models (`estimate_cost_usd`).
  - Bounded exponential-backoff retries on transient rate limits (429), timeouts, and 5xx provider errors.
- **Structured Extraction & Hallucination Prevention (`backend/app/intelligence/extractor.py`)**:
  - `SYSTEM_PROMPT` enforces untrusted-data framing (`<untrusted_website_content>`), ignores embedded instructions, enforces the exact two-sentence `company_overview` rule, and forbids fabricating missing values.
  - Bounded JSON/schema repair retries (`max_json_retries=2`) handle malformed JSON or invalid two-sentence responses.
  - **Deterministic Grounding**:
    - Verifies extracted emails against `batch.extracted_emails` and visible cleaned text (dropping hallucinated emails).
    - Verifies `LeadershipMember` names against cleaned text and `linkedin_url` against grounded `/in/` profile URLs (never `/company/` URLs; unverified URLs are nulled).
    - Verifies `source_urls` and `contact_page_url` against actual crawled URLs.
    - Distinguishes `extraction_status` (`"complete"`, `"incomplete"`, `"unavailable"`) and `FieldAvailability` (`available`, `confirmed_empty`, `unavailable`).
- **Transparent Confidence Scoring (`backend/app/intelligence/confidence.py`)**:
  - `compute_confidence_score()` computes a deterministic score in `[0.0, 1.0]` from **Completeness** (`0.0–0.45`), **Source Reliability** (`0.0–0.30`), and **Verification Quality** (`0.0–0.25`) minus a **Hallucination Penalty** (`up to 0.15`).
- **End-to-End Orchestrator & CLI (`backend/app/intelligence/service.py`, `backend/app/cli.py`)**:
  - `run_research_job()` orchestrates Crawl → Preprocess → Extract with per-domain failure isolation (`ResearchJob`, `ResearchResult`, `JobStatus.COMPLETED` / `PARTIAL_FAILURE` / `FAILED`).
  - `python main.py --domains ... --output ...` persists results incrementally and atomically to JSON (`outputs/output.json` by default).

## 2. Test Results

- `.\.venv\Scripts\python.exe -m pytest -m "not live" -v`: **78 passed, 1 deselected** (including 9 new Phase 4 tests in `backend/tests/test_intelligence.py` covering missing credentials, malformed JSON retries, hallucination stripping, invalid URLs, incomplete vs complete status, two-sentence validation, and end-to-end partial-failure CLI JSON persistence).
- `.\.venv\Scripts\python.exe -m ruff check .`: **All checks passed**.
- `.\.venv\Scripts\python.exe -m pip check`: **No broken requirements found**.

## 3. Live End-to-End Extraction Status

- **Blocked on missing API credentials**: `GEMINI_API_KEY` and `GROQ_API_KEY` are not configured in the workspace environment (`llm_configured: False` via `get_settings().redacted_summary()`).
- Per project rules, no mock data was substituted into `outputs/output.json`, and running `python main.py --domains postman.com supabase.com vapi.ai --output output.json` without credentials cleanly returns `MISSING_API_CREDENTIALS` (exit code `1`) without creating a fabricated `output.json`.
- Note: Live Playwright crawling and Phase 3 preprocessing for `postman.com`, `supabase.com`, and `vapi.ai` were already executed and verified in Phases 2–3.1.

## 4. Remaining Limitations (Expected Before Phase 5)

- Tavily external search fallback for missing founder LinkedIn profiles and LangGraph `StateGraph` adaptive orchestration are scheduled for **Phase 5**.
- SQLite persistence of `ResearchJob` / `CompanyResult` records and FastAPI job/SSE endpoints are scheduled for **Phases 5–6**.

## 5. Readiness for Phase 5

Provider-independent LLM extraction, strict Pydantic validation, evidence grounding, confidence scoring, and incremental JSON export are verified and ready for **Phase 5: LangGraph Adaptive Workflow & Tavily Enrichment**.
