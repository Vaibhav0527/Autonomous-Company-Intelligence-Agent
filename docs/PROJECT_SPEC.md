# LeadScope — Project Specification

## 1. Objective

LeadScope is an autonomous Python company intelligence agent and full-stack research dashboard built for the SoftwareBrio AI Engineer Intern take-home assignment. Given one or more company domains, LeadScope browses public websites with Playwright, discovers high-signal pages, cleans HTML into token-budgeted text, extracts structured intelligence via an LLM, validates outputs with strict Pydantic v2 schemas, persists results in SQLite, and exports JSON.

## 2. Mandatory Test Domains

- `postman.com`
- `supabase.com`
- `vapi.ai`

## 3. Mandatory Extraction Fields

- **Company Overview**: Exactly two sentences summarizing what the company does and who it serves (or `null` if unavailable).
- **Target Audience / ICP**: Ideal Customer Profile and primary buyer/user segment.
- **Public Contact Emails**: Publicly listed contact/support/sales email addresses, distinguishing `unavailable` (`null`) from `confirmed_empty` (`[]`).
- **Leadership**: Names, roles, and public LinkedIn profile URLs when discoverable.
- **Confidence Score**: Normalized score between `0.0` and `1.0`.

## 4. Mandatory & Bonus Capabilities

### Mandatory
- JavaScript-rendered website support via Playwright
- Dynamic relevant-page discovery (homepage navigation, footer, sitemap/internal links)
- Content cleaning and token-budget optimization (BeautifulSoup4 + Trafilatura)
- Strict Pydantic v2 structured outputs
- Graceful handling of timeouts, 404s, rate limits, and bot blockers
- Independent failure handling per company domain
- Standalone Python CLI (`python main.py --domains ...`)
- Real generated `outputs/output.json`
- Connected React + TypeScript research dashboard

### Bonus
- Tavily external search for missing founder/leadership LinkedIn profiles
- LangGraph-based adaptive research workflow
- Token usage and estimated API cost tracking per domain

## 5. Eight-Phase Roadmap

1. **Phase 1 — Foundation & Contracts**: Project structure, venv/dependencies, frontend scaffold + design tokens, centralized config, Pydantic v2 schemas, domain validation, structured logging, error hierarchy, SQLite init, FastAPI `/api/health`, CLI skeleton, and core docs.
2. **Phase 2 — Playwright Crawler & Page Discovery**: Dynamic JS-rendered fetching, robots/sitemap & link discovery, page categorization, timeout/404/rate-limit/bot-blocker resilience.
3. **Phase 3 — Content Cleaning & Token Optimization**: BeautifulSoup4 + Trafilatura boilerplate removal, email & LinkedIn regex extraction, priority-based token budgeting.
4. **Phase 4 — LLM Extraction & Tavily Enrichment**: Gemini/Groq structured output extraction, two-sentence validation/repair, Tavily fallback for missing LinkedIn URLs, confidence scoring, token/cost tracking.
5. **Phase 5 — LangGraph Adaptive Workflow & Persistence**: StateGraph orchestration per domain, concurrent domain execution with independent failure isolation, SQLite persistence, CLI `output.json` export.
6. **Phase 6 — Backend Job & Streaming API**: Job submission, status polling, SSE/progress events, result retrieval, JSON export endpoints.
7. **Phase 7 — Editorial Research Dashboard**: Full React + TypeScript UI implementing the LeadScope Design System, live progress view, dossier inspection, source citations, and cost/token breakdown.
8. **Phase 8 — End-to-End Verification & Polish**: Live runs against `postman.com`, `supabase.com`, `vapi.ai`, Playwright UI tests, final `output.json` verification, and documentation review.

## 6. Acceptance Checklist

- [x] Phase 1: Modular backend & frontend structure initialized
- [x] Phase 1: Centralized config loads safely without API keys
- [x] Phase 1: All 13+ Pydantic v2 schemas typed and tested
- [x] Phase 1: `GET /api/health` and SQLite initialization verified
- [x] Phase 1: CLI `--help` and `--domains` validation verified
- [ ] Phase 2: Playwright crawler & dynamic page discovery
- [ ] Phase 3: HTML cleaning & token optimization
- [ ] Phase 4: Gemini/Groq structured extraction + Tavily enrichment
- [ ] Phase 5: LangGraph workflow + `outputs/output.json` generation
- [ ] Phase 6: Job & progress API endpoints
- [ ] Phase 7: Complete React editorial research dashboard
- [ ] Phase 8: Full E2E verification on `postman.com`, `supabase.com`, `vapi.ai`
