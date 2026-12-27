# LeadScope — Phase 4.2 Corrective Implementation Report

## 1. Issues Fixed

1. **Person-Bounded Context Windowing (`backend/app/intelligence/extractor.py`)**:
   - Fixed `_find_person_contexts()` so adjacent lines with roles/URLs (e.g., `Alice Wong, CEO` followed by `Bob Patel, CTO https://www.linkedin.com/in/bobpatel`) never merge across person boundaries. Merging with `next_line` now occurs only when the current line is strictly a bare name (`line.strip() == full_name_lower`) and `next_line` does not contain another person's name.
   - Added `_slice_person_segment()` to isolate multiple executives appearing on the same line (splitting at other person names, `;`, `|`, and `. `) so roles and LinkedIn URLs stay bound to the same evidenced person.
   - Added `_is_plausible_person_name()` to prevent role/navigation phrases (e.g., `"CTO LinkedIn"`) from being misidentified as person boundaries.
2. **Paragraph Leadership Preservation (`backend/app/processing/cleaner.py`)**:
   - Added `"p"` to `_extract_leadership_relationships()` candidate elements so `<p>Name, Role <a href="...">LinkedIn</a></p>` blocks preserve their person-role-LinkedIn association.
3. **Gemini API Compatibility & Default Model (`backend/app/intelligence/llm_client.py`, `backend/app/core/config.py`)**:
   - Added `_gemini_compatible_schema()` in `GeminiLLMClient` to strip `"additionalProperties"` from the OpenAPI schema sent to Gemini (fixing `400 INVALID_ARGUMENT`) while retaining `ConfigDict(extra="forbid")` for strict local Pydantic validation.
   - Updated default `LLM_MODEL` in `Settings` to `gemini-3.5-flash-lite` after live verification showed `gemini-2.5-flash` returning `404 NOT_FOUND` for new API keys.
4. **Test Isolation (`backend/tests/test_database_and_api.py`, `backend/tests/test_cli.py`)**:
   - Used `monkeypatch.setenv("GEMINI_API_KEY", "")` instead of `delenv` so tests verifying unconfigured-key behavior remain deterministic even when `.env` contains a live key.

## 2. Test & Lint Results

- `.\.venv\Scripts\python.exe -m pytest -m "not live" -v`: **84 passed, 1 deselected in 23.04s** (all 82 prior tests + 2 new Phase 4.2 regression tests in `backend/tests/test_phase4_2_regressions.py`).
- `.\.venv\Scripts\python.exe -m ruff check .`: **All checks passed**.
- `.\.venv\Scripts\python.exe -m pip check`: **No broken requirements found**.

## 3. Real End-to-End Pipeline Execution (`output.json`)

Executed: `.\.venv\Scripts\python.exe main.py --domains postman.com supabase.com vapi.ai --output output.json` (using `LLM_MODEL=gemini-3.5-flash-lite`)

- **Overall Job Status**: `completed` (`3/3` domains succeeded; transient `503` on `vapi.ai` recovered automatically via `0.75s` backoff retry).
- **Total Provider Token Usage**: `29,480` tokens (`28,237` prompt + `1,243` completion).

| Domain | Status / Extraction | Confidence | Tokens | Pages | Emails | Leadership Extracted |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `vapi.ai` | `completed` / `complete` | `0.775` | `5,976` | 10/10 | `[]` (`confirmed_empty`) | `Jason Mitura` (`role: null`), `Jayson Noland` (`CFO`) |
| `supabase.com` | `completed` / `complete` | `0.91` | `11,111` | 10/10 | 5 emails (`legal@`, `privacy@`, `abuse@`, `security@`, `help-events@`) | `[]` (`confirmed_empty`) |
| `postman.com` | `completed` / `complete` | `0.8` | `12,393` | 10/10 | 3 emails (`info@`, `info-jp@`, `help@`) | `Abhinav Asthana` (`CEO and co-founder`), `Ankit Sobti`, `Abhijit Kane` |

All extracted overviews are exactly two sentences, all emails and leaders are grounded in crawled pages with zero hallucinated LinkedIn URLs, and every domain includes traceable `SourceEvidence` citations.

## 4. Remaining Limitations (Expected Before Phase 5)

- Tavily external search for missing founder LinkedIn profiles (`Abhinav Asthana`, `Ankit Sobti`, `Abhijit Kane`, etc.) and LangGraph adaptive workflow orchestration are scheduled for **Phase 5**.
- `estimated_cost_usd` is `null` for `gemini-3.5-flash-lite` until pricing rates are configured.

## 5. Readiness for Phase 5

Person-bounded leadership verification, strict schema enforcement, and live end-to-end Gemini extraction are verified and ready for **Phase 5: LangGraph Adaptive Workflow & Tavily Enrichment**.
