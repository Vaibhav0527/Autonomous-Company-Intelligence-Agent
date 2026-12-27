# LeadScope — Phase 5 Report

## 1. Implemented Bonus Capabilities

Phase 5 completes all three assignment bonus requirements on top of the existing Phase 1–4 architecture:

1. **Adaptive LangGraph Agent (`backend/app/agents/research_graph.py`)**:
   - Implemented `AdaptiveResearchWorkflow` using `langgraph.graph.StateGraph` with 8 nodes: `discover_homepage`, `select_pages`, `crawl_pages`, `preprocess_content`, `extract_intelligence`, `evaluate_completeness`, `enrich_linkedin`, and `finalize`.
   - **Adaptive Navigation**: `evaluate_completeness` inspects missing `leadership` and `emails`; when uncrawled `TEAM`/`ABOUT`/`CAREERS` or `CONTACT` pages exist within budget, it routes to `crawl_more` and `select_pages` prioritizes those categories.
   - **Bounded Execution**: Enforces `max_steps` (default `10`), `max_pages` (`MAX_PAGES_PER_DOMAIN`), `timeout_budget_s` (`REQUEST_TIMEOUT * 4`), and skips redundant LLM calls when no new pages or cleaned content are available.
   - **Readable Execution Trace**: Records per-step `step`, `node`, `action`, `outcome`, and `duration_ms` on `ResearchResult.execution_trace` without exposing private model reasoning.
2. **Tavily External Search (`backend/app/intelligence/tavily_search.py`)**:
   - Implemented `TavilySearchClient` (`tavily-python`) and `enrich_missing_linkedin_profiles()` to search for missing founder/executive LinkedIn profiles using verified name, company, and role.
   - Validates `/in/` URLs, requires full name + target company association in title/content, rejects `/company/` URLs and ambiguous tied matches, and preserves `SourceEvidence(source_type="tavily")`.
   - Gracefully continues when `TAVILY_API_KEY` is unconfigured (`create_search_client()` returns `None`).
3. **Usage & Cost Tracking (`backend/app/schemas/common.py`, `backend/app/schemas/job.py`, `backend/app/intelligence/llm_client.py`)**:
   - Extended `TokenUsage` with `llm_requests`, `search_requests`, `estimated_search_cost_usd`, and `pricing_source`.
   - Extended `ResearchResult` with `pages_visited`, `duration_ms`, and `execution_trace`.
   - Added documented model pricing (`PRICING_TABLE_SOURCE = "Google Gemini & Groq published pricing (2026-12)"`) and distinguished unknown cost (`None`) from zero cost (`0.0`).

## 2. Test & Quality Verification

- `.\.venv\Scripts\python.exe -m pytest -m "not live" -v`: **92 passed, 1 deselected in 21.95s** (88 prior tests + 4 new Phase 5 tests in `backend/tests/test_phase5_agent_and_tavily.py` covering pricing, Tavily identity/ambiguity validation, adaptive round-2 LangGraph crawling + Tavily enrichment, and blocked-homepage 0-LLM-call short-circuiting).
- `.\.venv\Scripts\python.exe -m ruff check .`: **All checks passed**.
- `.\.venv\Scripts\python.exe -m pip check`: **No broken requirements found**.

## 3. Live 3-Domain LangGraph Execution (`output.json`)

Executed: `.\.venv\Scripts\python.exe main.py --domains postman.com supabase.com vapi.ai --output output.json` (`LLM_MODEL=gemini-3.5-flash-lite`, `TAVILY_API_KEY` unconfigured so search gracefully skipped with `search_requests=0`).

- **Overall Status**: `completed` (`3/3` domains)
- **Aggregate Usage**: `29,684` tokens (`27,830` prompt + `1,854` completion), `4` LLM requests, `0` search requests, `estimated_cost_usd: null` (unknown pricing for `gemini-3.5-flash-lite`).

| Domain | Status | Duration | Pages Visited / Discovered | Steps | LLM Reqs / Tokens | Confidence | Key Extracted Signals |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `supabase.com` | `completed` | 57,117 ms | 8 / 180 | 7 | 1 / 10,066 | `0.610` | 5 emails (`legal@`, `privacy@`, `abuse@`, `security@`, `help-events@`) |
| `postman.com` | `completed` | 63,742 ms | 8 / 94 | 7 | 1 / 9,494 | `0.800` | 3 emails (`info@`, `info-jp@`, `help@`); `Abhinav Asthana`, `Ankit Sobti`, `Abhijit Kane` |
| `vapi.ai` | `completed` | 65,923 ms | 10 / 45 | 12 (adaptive round 2) | 2 / 10,124 | `0.850` | `support@vapi.ai`; `[]` (`confirmed_empty`) leadership |

## 4. Remaining Limitations (Expected Before Phases 6–7)

- `TAVILY_API_KEY` is not configured in `.env`, so live Tavily LinkedIn enrichment was verified via unit tests (`test_tavily_enrichment_validates_identity_and_rejects_ambiguous`) while live CLI runs gracefully skipped search (`search_requests=0`).
- `supabase.com/company` lists angel investors with external roles (e.g., `"Vercel Founder"`, `"GitHub CTO"`) without a Markdown `##` heading separator, so external-company role filtering can be refined further in Phase 6/8.
- SQLite job/result persistence and FastAPI job/SSE endpoints are scheduled for **Phase 6**, and the full React editorial dashboard is scheduled for **Phase 7**.

## 5. Readiness for Phase 6

The adaptive LangGraph workflow, Tavily search integration, usage/cost tracking, and execution traces are verified and ready for **Phase 6: Backend Job & Streaming API**.
