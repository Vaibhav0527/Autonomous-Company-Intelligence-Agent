# LeadScope — Architecture

## 1. System Overview

LeadScope separates **autonomous intelligence execution** (Python backend + CLI) from **research inspection** (React + TypeScript dashboard), sharing a single SQLite persistence layer and strict Pydantic v2 data contracts.

```
[CLI / React UI]
       │
       ▼
[FastAPI / Service Layer] ──► [SQLite (ResearchJobRecord, CompanyResultRecord)]
       │
       ▼
[LangGraph Adaptive Workflow (per domain, isolated failures)]
  ├── 1. Domain Normalization & Validation (app/utils/domain.py)
  ├── 2. Dynamic Page Discovery & Crawling (app/crawler/) [Phase 2]
  ├── 3. HTML Cleaning & Token Budgeting (app/processing/) [Phase 3]
  ├── 4. Structured LLM Extraction + Tavily Enrichment (app/intelligence/) [Phase 4]
  └── 5. Pydantic Validation & Confidence Scoring (app/schemas/)
```

## 2. Module Responsibilities

| Module | Responsibility | Phase |
| :--- | :--- | :--- |
| `backend/app/core/` | `pydantic-settings` config, structured JSON logging with secret redaction, exception hierarchy | Phase 1 |
| `backend/app/utils/` | Canonical domain normalization and strict RFC-style validation | Phase 1 |
| `backend/app/schemas/` | Typed Pydantic v2 contracts (`DomainInput`, `CompanyIntelligence`, `ResearchJob`, etc.) | Phase 1 |
| `backend/app/database/` | SQLAlchemy ORM (`research_jobs`, `company_results`, `company_emails`, `leadership_members`, `source_evidence`, `agent_events`), WAL mode, safe migrations, repository | Phase 1 / 6 |
| `backend/app/api/` | FastAPI app factory, lifespan recovery/shutdown, `/api/health`, `/api/config/status`, `/api/research`, `/api/history`, `/api/companies`, `/api/analytics` | Phase 1 / 6 |
| `backend/app/crawler/` | Playwright browser pool, dynamic link discovery, resilient page fetching | Phase 2 |
| `backend/app/processing/` | BeautifulSoup4 + Trafilatura cleaning, regex email/LinkedIn extraction, token budgeting | Phase 3 |
| `backend/app/intelligence/` | Gemini/Groq structured extraction, Tavily founder LinkedIn lookup, cost tracking | Phase 4 |
| `backend/app/agents/` | LangGraph `StateGraph` coordinating adaptive retries and enrichment | Phase 5 |
| `backend/app/services/` | `ResearchJobManager`, `EventBus` (SSE + SQLite replay), JSON/CSV `export_service` | Phase 6 |

## 3. Phase 6 Persistence, Execution & Single-Process Constraints

- **Shared Pipeline:** Both the standalone CLI (`main.py`) and FastAPI (`ResearchJobManager`) invoke `AdaptiveResearchWorkflow` + `PlaywrightCrawler` + `create_llm_client` + `create_search_client`.
- **Single-Process Async Execution:** `ResearchJobManager` runs background `asyncio.Task`s inside the FastAPI process (`--workers 1`), bounded by `MAX_CONCURRENT_JOBS` and `MAX_CONCURRENT_DOMAINS`. On startup, `ResearchRepository.recover_interrupted_jobs()` marks any `queued`/`running` jobs from a prior crash/restart as `interrupted` rather than leaving stale active rows or marking them successful.
- **SSE & Replay:** `EventBus.publish()` persists each event to `agent_events` before fanning out to connected subscribers, enabling `Last-Event-ID` / `last_event_id` replay on reconnection and graceful client disconnects without cancelling active jobs.

## 3. Data Contracts & Availability Semantics

LeadScope explicitly distinguishes **unavailable data** from **confirmed empty results**:
- `FieldAvailability.UNAVAILABLE` + `None`: Extraction failed, page was blocked, or field was not evaluated.
- `FieldAvailability.CONFIRMED_EMPTY` + `[]`: Relevant pages were crawled and inspected, and zero items were found.
- `FieldAvailability.AVAILABLE` + populated list/value: Verified data with `SourceEvidence` citations.

## 4. Security & Resilience Principles

- API keys (`GEMINI_API_KEY`, `GROQ_API_KEY`, `TAVILY_API_KEY`) are loaded server-side as `SecretStr`, never exposed to the frontend, and filtered from logs by `SecretRedactionFilter`.
- Each domain executes independently so a timeout or bot block on one company never aborts the batch.
