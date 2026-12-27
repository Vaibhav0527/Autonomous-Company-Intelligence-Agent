# LeadScope — Phase 4.3 Corrective Implementation Report

## 1. Issues Fixed

1. **Real Customer Testimonial & External Affiliation Filtering (`backend/app/processing/cleaner.py`, `backend/app/intelligence/extractor.py`)**:
   - Enhanced `_is_inside_testimonial()` in `cleaner.py` to detect immediate parent attribution cards (`div`/`li`/`article` ≤ 500 chars containing quotation marks) while never decomposing layout tags (`html`, `body`, `main`).
   - Added `_EvidenceEntry` quote-proximity tracking (`quote_proximity=3`), `PageCategory.CUSTOMERS` exclusion, `_NON_LEADERSHIP_HEADING_RE` (excluding `investors`, `backers`, `advisors`, `customers`, `testimonials`, `case studies`, `partners` sections), and `_has_company_affiliation()` in `extractor.py`.
   - Updated `SYSTEM_PROMPT` to explicitly forbid extracting customer testimonial authors, investors, advisors, case-study participants, podcast/blog guests, or executives from other companies.
2. **Infinite Loop Prevention (`backend/app/schemas/intelligence.py`, `backend/app/intelligence/extractor.py`)**:
   - Added non-blank name validators on both `LeadershipMember` and `_RawLeadershipItem` to reject empty and whitespace-only names (`"   "`).
   - Replaced `while True` in `_slice_person_segment()` with a bounded `for _ in range(len(line) + 1)` loop and strict forward progress (`search_start = max(search_start + 1, after_name)`), and added empty/whitespace guards to `_slice_person_segment()` and `_find_person_contexts()`.
3. **Confidence Calibration (`backend/app/intelligence/confidence.py`)**:
   - Distinguished verified presence (`AVAILABLE`: `0.075`) from verified absence (`CONFIRMED_EMPTY`: `0.025`) in completeness scoring.
   - Deduplicated source citations by unique evidence URL (excluding `llm_citation` padding) so repeated citations cannot inflate verification quality.
   - Capped total confidence at `0.85` when both `leadership` and personal LinkedIn profiles are absent.

## 2. Modified & Added Files

- Modified: `backend/app/schemas/intelligence.py`
- Modified: `backend/app/processing/cleaner.py`
- Modified: `backend/app/intelligence/extractor.py`
- Modified: `backend/app/intelligence/confidence.py`
- Added: `backend/tests/test_phase4_3_regressions.py`
- Preserved comparison artifact: `outputs/output_phase4_2.json`
- Regenerated live output: `output.json`
- Added: `docs/PHASE_04_3_REPORT.md`

## 3. Regression & Quality Checks

- `.\.venv\Scripts\python.exe -m pytest -m "not live" -v`: **88 passed, 1 deselected in 20.84s** (84 prior tests + 4 new Phase 4.3 tests in `test_phase4_3_regressions.py`).
- `.\.venv\Scripts\python.exe -m ruff check .`: **All checks passed**.
- `.\.venv\Scripts\python.exe -m pip check`: **No broken requirements found**.

## 4. Before / After Live Pipeline Comparison (`gemini-3.5-flash-lite`)

Preserved prior run: `outputs/output_phase4_2.json`  
Regenerated run: `output.json` (`.\.venv\Scripts\python.exe main.py --domains postman.com supabase.com vapi.ai --output output.json` with `LLM_MODEL=gemini-3.5-flash-lite`; note `.env` still has `LLM_MODEL=gemini-2.5-flash` which returns `404` for new keys, whereas `Settings` default and this execution use `gemini-3.5-flash-lite`).

| Domain | Phase 4.2 Confidence / Leaders | Phase 4.3 Confidence / Leaders | Emails Preserved | Tokens (4.2 → 4.3) |
| :--- | :--- | :--- | :--- | :--- |
| `vapi.ai` | `0.775` / `['Jason Mitura', 'Jayson Noland']` | `0.667` / `[]` (`confirmed_empty`) | `[]` (`confirmed_empty`) | `5,976` → `5,887` |
| `postman.com` | `0.800` / `['Abhinav Asthana', 'Ankit Sobti', 'Abhijit Kane']` | `0.800` / `['Abhinav Asthana', 'Ankit Sobti', 'Abhijit Kane']` | 3 emails (`info@`, `info-jp@`, `help@`) | `12,393` → `12,173` |
| `supabase.com` | `0.910` / `[]` (`confirmed_empty`) | `0.880` / `['Tracy Lane']` (`available`) | 5 emails (`legal@`, `privacy@`, `abuse@`, `security@`, `help-events@`) | `11,111` → `11,566` |

- **Total Tokens**: `29,480` → `29,219` (`28,027` prompt + `1,192` completion).
- All three company overviews remain exactly two sentences.

## 5. Remaining Limitations (Expected Before Phase 5)

- Tavily external search for missing founder LinkedIn profiles and LangGraph adaptive workflow orchestration are scheduled for **Phase 5**.
- `supabase.com/company` lists `Tracy Lane` without a Markdown `##` heading separator on the investor/community section; Phase 5's LangGraph verification/Tavily step can further disambiguate ambiguous `ABOUT`-page names.

## 6. Readiness for Phase 5

Customer testimonial filtering, loop-safe person-context matching, and calibrated confidence scoring are verified and ready for **Phase 5: LangGraph Adaptive Workflow & Tavily Enrichment**.
