# LeadScope — Autonomous Company Intelligence Agent

LeadScope is a local-first autonomous company intelligence platform built for the **SoftwareBrio AI Engineer Intern** take-home assignment. Given a list of company domains, it renders JavaScript-heavy websites with headless Chromium, discovers and prioritizes high-signal pages, strips boilerplate while preserving visible contact and leadership context, extracts strict Pydantic-validated intelligence via Gemini (with configurable Groq support), enriches missing founder LinkedIn profiles via Tavily, and streams live progress to an editorial React + TypeScript dashboard.

---

## Key Features

- **Autonomous LangGraph Workflow:** Stateful 8-node agent (`discover_homepage` -> `select_pages` -> `crawl_pages` -> `preprocess_content` -> `extract_intelligence` -> `evaluate_completeness` -> `enrich_linkedin` -> `finalize`) with adaptive round-2 crawling and strict step, depth, request, and timeout budgets.
- **Playwright JS Rendering & Network Safety:** Isolated per-company browser contexts, `robots.txt` compliance, per-host crawl-delay scheduling, SSRF protection blocking localhost/private IPs across redirects, and graceful handling of 404, 403, 429, 5xx, and CAPTCHA/bot-block pages.
- **Token-Optimized Content Cleaning:** BeautifulSoup4 + Trafilatura preprocessing that strips hidden DOM traps (`display:none`, `aria-hidden`, `opacity:0`) before signal extraction, deduplicates content, and enforces exact formatted-context token budgets.
- **Strict Grounded LLM Extraction:** Pydantic v2 validation requiring an exact two-sentence overview, target ICP, verified public emails, target-company leadership (excluding customer testimonials, investors, and external-org executives), and traceable source URLs.
- **Tavily External Search:** Searches for missing founder/executive LinkedIn profiles with strict owner-name, URL slug, and company-affiliation verification.
- **Real-Time FastAPI + SSE + SQLite:** Asynchronous job manager (`POST /api/research`, `cancel`, `retry`), Server-Sent Events with `Last-Event-ID` replay and attempt tracking, normalized SQLite persistence with restart recovery, analytics, and formula-safe CSV/JSON exports.
- **Editorial Research Dashboard:** React 18 + TypeScript + Tailwind CSS UI with Overview, Workspace, Results, Company Dossier, History, Analytics, and Settings views.

---

## Technology Stack

- **Backend:** Python 3.11+, FastAPI, Uvicorn, Playwright, BeautifulSoup4, Trafilatura, Pydantic v2, pydantic-settings, LangGraph, SQLAlchemy, SQLite (WAL mode), `google-genai`, `groq`, `tavily-python`, `pytest`, `ruff`
- **Frontend:** React 18, TypeScript, Vite, Tailwind CSS, Framer Motion, Lucide React, Playwright

---

## Architecture

```mermaid
flowchart LR
  CLI["Python CLI (main.py)"] --> WF["LangGraph Adaptive Workflow"]
  UI["React Dashboard (Vite)"] --> API["FastAPI + JobManager + SSE"]
  API --> DB["SQLite (WAL + Normalized Tables)"]
  API --> WF
  WF --> PW["Playwright Crawler + Network Safety"]
  PW --> PREP["BS4 + Trafilatura + Token Budget"]
  PREP --> LLM["Gemini / Groq Structured Extraction"]
  LLM --> TAV["Tavily LinkedIn Enrichment"]
  TAV --> CONF["Grounding & Confidence Calibration"]
  CONF --> EXP["JSON / Formula-Safe CSV Export"]
```

### Agent Decision Flow

1. **Discover Homepage:** Validates domain, checks `robots.txt`, renders homepage with Playwright, and merges HTML links + `sitemap.xml` candidates.
2. **Initial Selection & Crawl:** Reserves page budget for adaptive follow-up and prioritizes `ABOUT`, `TEAM`, `CONTACT`, `PRODUCT`, and `PRICING` pages.
3. **Clean & Budget:** Strips hidden/boilerplate HTML off the event loop (`asyncio.to_thread`), extracts deterministic emails and company/personal LinkedIn links, and packs semantic chunks within `MAX_INPUT_TOKENS`.
4. **Extract & Evaluate:** Calls Gemini/Groq under a shared `LLMRequestBudget` (counting provider retries and JSON repair retries). If leadership or emails are missing and `MAX_AGENT_STEPS` (`15`) / `MAX_CRAWL_DEPTH` (`2`) allow, triggers adaptive round-2 crawling; if leadership or LinkedIn URLs remain missing, routes to Tavily enrichment.

---

## Folder Structure

```text
├── backend/
│   ├── app/
│   │   ├── api/          # FastAPI app, lifespan, middleware, and route modules
│   │   ├── agents/       # LangGraph AdaptiveResearchWorkflow
│   │   ├── core/         # Settings, structured logging, exception hierarchy
│   │   ├── crawler/      # Playwright crawler, discovery, robots, SSRF safety
│   │   ├── database/     # SQLAlchemy ORM models, WAL session, migrations, repository
│   │   ├── intelligence/ # Gemini/Groq clients, grounding extractor, confidence, Tavily
│   │   ├── processing/   # BS4/Trafilatura cleaner, token budgeting, pipeline
│   │   ├── schemas/      # Pydantic v2 domain, intelligence, job, and API contracts
│   │   ├── services/     # ResearchJobManager, EventBus (SSE), JSON/CSV exports
│   │   └── utils/        # Domain normalization & validation
│   └── tests/            # Offline regression tests and optional live checks
├── frontend/
│   ├── src/
│   │   ├── components/   # BrandMark, StatusBadge
│   │   ├── layouts/      # Responsive AppShell
│   │   ├── pages/        # Home, Workspace, Results, Company, History, Analytics, Settings
│   │   ├── services/     # Typed REST client & SSE connection helper
│   │   ├── styles/       # Warm Ivory / Sage Green / Dusty Rose / Dark Teal tokens
│   │   └── types/        # TypeScript API interfaces
│   └── tests/            # Playwright E2E & regression suites (e2e.spec.ts, regressions.spec.ts)
├── docs/                 # Architecture, API reference, phase reports, QA & Loom script
├── main.py               # Standalone Python CLI entry point
├── output.json           # Verified 3-domain JSON output
├── output.csv            # Verified 3-domain formula-safe CSV export
├── .env.example          # Safe environment template
└── requirements.txt      # Python dependencies
```

---

## Local setup

Use Python 3.11+ and Git. The optional dashboard requires Node.js 20.19+ on the 20.x line or 22.12+ on a newer line, plus npm. Run commands from the repository root unless indicated.

### Python environment

Windows PowerShell

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
if (!(Test-Path .env)) { Copy-Item .env.example .env }
```

macOS or Linux

```bash
python3 -m venv .venv
source .venv/bin/activate
test -f .env || cp .env.example .env
```

With the environment activated on either platform, install the dependencies and Chromium.

```sh
python -m pip install -r requirements.txt
python -m playwright install chromium
python main.py --help
```

### Review the saved run without API keys

[output.json](output.json) and [output.csv](output.csv) contain the verified three-company live run (`job_id`: `018ca085-2c6d-4820-9765-ee71c3574427`). Import it once into the local dashboard database to inspect results without spending API credits. Duplicate job IDs are rejected to protect existing records. Imported records include a warning in the company detail view.

```sh
python main.py --import-json output.json
python -m uvicorn backend.app.api.app:app --host 127.0.0.1 --port 8000
```

Open a second terminal at the repository root.

```sh
cd frontend
npm ci
npm run dev
```

Open [the dashboard](http://127.0.0.1:5173) and choose **History → Results**. The [API explorer](http://127.0.0.1:8000/docs) documents each endpoint.

### Run live research

Set `GEMINI_API_KEY` and the corresponding `LLM_MODEL` in `.env`, or configure `LLM_PROVIDER=groq`, `GROQ_API_KEY` and a compatible Groq model. Add `TAVILY_API_KEY` for optional official-domain and LinkedIn searches. Keep keys server-side. Restart the API after changing settings. Live calls can incur charges.

The CLI runs independently of the web server. Save a new run separately so that an interrupted or blocked crawl cannot overwrite the submitted sample. Use a different filename for each run you want to retain.

```sh
python main.py --domains postman.com supabase.com vapi.ai --output outputs/review.json --csv outputs/review.csv
```

Inspect the status and evidence for each domain before promoting a run to the submission files. To display that same batch in the dashboard, run `python main.py --import-json outputs/review.json`. Alternatively start a job from Workspace to watch live events. Submitting the domains again in the UI starts a separate billable run.

For browser-only inspection without an LLM key, run `python main.py --domains postman.com --crawl-only` or use `--preprocess`. Both need network access.

## Key API Endpoints

- `GET /api/health` & `GET /api/config/status` — Service, SQLite, Chromium, and secret-free credential readiness
- `POST /api/research` — Queue async job (`202 Accepted` with `job_id`)
- `GET /api/research/{job_id}` & `GET /api/research/{job_id}/results` — Job status and domain results
- `GET /api/research/{job_id}/events` — SSE live stream with `Last-Event-ID` & `min_attempt` replay
- `POST /api/research/{job_id}/cancel` & `POST /api/research/{job_id}/retry` — Cooperative cancellation & failed-domain-only retry
- `GET /api/research/{job_id}/export/json` & `GET /api/research/{job_id}/export/csv` — UTF-8 JSON and formula-safe CSV downloads
- `GET /api/history`, `GET /api/companies/{result_id}`, `GET /api/analytics` — Paginated history, full company dossiers, and DB-backed telemetry

Example `POST /api/research`:
```powershell
$body = @{ domains = @("postman.com", "supabase.com", "vapi.ai"); max_pages_per_domain = 10; enable_external_search = $true } | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/api/research" -ContentType "application/json" -Body $body
```

---

## Example Verified Output (`postman.com` from `output.json`)

```json
{
  "company_name": "Postman",
  "domain": "postman.com",
  "company_overview": "Postman is an API platform for building and using APIs that simplifies each step of the API lifecycle and streamlines collaboration. It serves developers, QA engineers, API and platform teams, and enterprises across the world.",
  "target_audience_icp": "Developers, QA engineers, API and platform teams, security and governance teams, and enterprises building, testing, managing, and distributing APIs at scale.",
  "contact_info": {
    "emails": ["info@postman.com", "info-jp@postman.com", "help@postman.com"],
    "emails_availability": "available"
  },
  "leadership": [
    {
      "name": "Abhinav Asthana",
      "role": "CEO and co-founder",
      "linkedin_url": "https://www.linkedin.com/in/abhinavasthana"
    },
    {
      "name": "Ankit Sobti",
      "role": null,
      "linkedin_url": "https://www.linkedin.com/in/ankit-sobti"
    },
    {
      "name": "Abhijit Kane",
      "role": null,
      "linkedin_url": null
    }
  ],
  "confidence_score": 0.79
}
```

---

## Confidence Scoring, Token Optimization & Resilience

- **Confidence Scoring (`backend/app/intelligence/confidence.py`):** Combines field completeness, high-signal page reliability, verification quality (weighted by leadership role & LinkedIn coverage and deduplicated evidence URLs), and hallucination penalties. Missing leadership/LinkedIn caps the score at `0.72` (`0.65` without emails), preventing inflated `1.0` scores on incomplete profiles.
- **Token & Cost Tracking (`backend/app/intelligence/llm_client.py`):** Tracks prompt/completion/total tokens, LLM calls (including retries), and Tavily search requests per domain, calculating USD estimates using unrounded intermediates against documented Gemini/Groq pricing (`2026-12-28`). Unknown model/search unit costs remain `null`.
- **Error Handling & Fallbacks:** SSRF checks validate every redirect destination; private/localhost URLs are blocked; transient 429/5xx errors use exponential backoff within `LLMRequestBudget`; partial round-1 intelligence is preserved if secondary extraction times out; CSV cells starting with `=`, `+`, `-`, `@`, `\t`, or `\r` are prefixed with `'` to prevent formula injection.

---

## Tests

The latest offline verification covered 125 Python tests (1 live test deselected) and 10 browser tests. See the [QA report](docs/FINAL_QA_REPORT.md) for scope and limitations.

From the root with the Python environment active, run the offline checks.

```sh
python -m ruff check .
python -m pytest -m "not live" -q
python -m pip check
```

After installing frontend dependencies, run the following in `frontend/`. Playwright starts the built preview on port 4173. Leave that port free. The tests use deterministic API responses and fallback fonts. They require neither a populated database nor paid providers.

```sh
npm run lint
npm run typecheck
npm run build
npx playwright install chromium
npx playwright test
```

## Application screenshots

These captures illustrate the dashboard layout. See the linked submission files for the exact saved data.

![Overview and domain input](docs/screenshots/overview.png)

| Workspace | Results |
| --- | --- |
| ![Workspace progress](docs/screenshots/workspace.png) | ![Research results](docs/screenshots/results.png) |

![Company dossier and source evidence](docs/screenshots/company.png)

![Usage analytics](docs/screenshots/analytics.png)

<details>
<summary>Mobile view</summary>

<img src="docs/screenshots/mobile.png" alt="Mobile overview" width="360">

</details>

## Technical Decisions, Limitations & Future Improvements

- **Local-First Single-Process Architecture:** FastAPI runs `ResearchJobManager` with `asyncio` semaphores and SQLite WAL mode instead of Redis/Celery, keeping setup zero-dependency while recovering interrupted jobs on restart. Scaling to multi-worker deployments would require an external queue.
- **Strict Grounding Trade-off:** Two Postman co-founder roles (`Ankit Sobti`, `Abhijit Kane`) and two LinkedIn URLs (`Abhijit Kane`, `Nikhil Gupta`) remain `null` in `output.json` because verified evidence for those fields was insufficient.
- **Tavily Search Cost:** `estimated_search_cost_usd` is `null` when searches execute because Tavily search responses do not include per-request USD billing.

---

## Documentation Index

- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) · [`docs/API_REFERENCE.md`](docs/API_REFERENCE.md) · [`docs/DESIGN_SYSTEM.md`](docs/DESIGN_SYSTEM.md)
- [`docs/REQUIREMENTS_TRACEABILITY.md`](docs/REQUIREMENTS_TRACEABILITY.md) · [`docs/FINAL_QA_REPORT.md`](docs/FINAL_QA_REPORT.md) · [`docs/LOOM_SCRIPT.md`](docs/LOOM_SCRIPT.md) · [`docs/SUBMISSION_CHECKLIST.md`](docs/SUBMISSION_CHECKLIST.md)
