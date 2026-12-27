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
| `backend/app/database/` | SQLAlchemy engine, SQLite directory creation, ORM models, health check | Phase 1 |
| `backend/app/api/` | FastAPI app factory, lifespan management, `/api/health`, future job/SSE routes | Phase 1 / 6 |
| `backend/app/crawler/` | Playwright browser pool, dynamic link discovery, resilient page fetching | Phase 2 |
| `backend/app/processing/` | BeautifulSoup4 + Trafilatura cleaning, regex email/LinkedIn extraction, token budgeting | Phase 3 |
| `backend/app/intelligence/` | Gemini/Groq structured extraction, Tavily founder LinkedIn lookup, cost tracking | Phase 4 |
| `backend/app/agents/` | LangGraph `StateGraph` coordinating adaptive retries and enrichment | Phase 5 |
| `backend/app/services/` | Job runner, concurrency semaphore, independent per-domain error isolation | Phase 5–6 |

## 3. Data Contracts & Availability Semantics

LeadScope explicitly distinguishes **unavailable data** from **confirmed empty results**:
- `FieldAvailability.UNAVAILABLE` + `None`: Extraction failed, page was blocked, or field was not evaluated.
- `FieldAvailability.CONFIRMED_EMPTY` + `[]`: Relevant pages were crawled and inspected, and zero items were found.
- `FieldAvailability.AVAILABLE` + populated list/value: Verified data with `SourceEvidence` citations.

## 4. Security & Resilience Principles

- API keys (`GEMINI_API_KEY`, `GROQ_API_KEY`, `TAVILY_API_KEY`) are loaded server-side as `SecretStr`, never exposed to the frontend, and filtered from logs by `SecretRedactionFilter`.
- Each domain executes independently so a timeout or bot block on one company never aborts the batch.
