# LeadScope — REST & SSE API Reference (Phase 6)

Base URL: `http://127.0.0.1:8000/api` (FastAPI OpenAPI docs at `/docs`, ReDoc at `/redoc`).  
All errors return a `StructuredError` JSON body with `X-Request-ID` header and no raw stack traces.

---

## 1. Health & Configuration

| Method | Path | Description | Status |
| --- | --- | --- | --- |
| `GET` | `/api/health` | Service status, SQLite connectivity, provider & key booleans | `200` |
| `GET` | `/api/config/status` | DB connectivity, Chromium availability, active provider/model, research limits (no secrets) | `200` |

---

## 2. Research Jobs

| Method | Path | Description | Status |
| --- | --- | --- | --- |
| `POST` | `/api/research` | Queue async multi-domain research job (`domains`, `max_pages_per_domain`, `enable_external_search`) | `202` |
| `GET` | `/api/research/{job_id}` | Job status, aggregate token usage/cost, and domain summaries | `200` / `404` |
| `GET` | `/api/research/{job_id}/results` | Per-domain results paired with database `result_id` | `200` / `404` |
| `GET` | `/api/research/{job_id}/events` | Server-Sent Events stream with `Last-Event-ID` / `last_event_id` replay & heartbeats | `200` / `404` |
| `POST` | `/api/research/{job_id}/cancel` | Cancel queued/running job, preserving completed domains | `200` / `404` |
| `POST` | `/api/research/{job_id}/retry` | Retry only failed domains of a finished/interrupted job | `202` / `404` / `409` |
| `GET` | `/api/research/{job_id}/export/json` | Download UTF-8 JSON report (`Content-Disposition: attachment`) | `200` / `404` |
| `GET` | `/api/research/{job_id}/export/csv` | Download formula-safe UTF-8 CSV (`Content-Disposition: attachment`) | `200` / `404` |

### `POST /api/research` Example
Request:
```json
{
  "domains": ["postman.com", "supabase.com", "vapi.ai"],
  "max_pages_per_domain": 10,
  "enable_external_search": true
}
```
Response (`202 Accepted`):
```json
{
  "job_id": "3ffb7fdd-e50b-4f23-8178-b47c8f940cd0",
  "status": "queued",
  "total_domains": 3,
  "domains": ["postman.com", "supabase.com", "vapi.ai"]
}
```

### Error Codes
- `409 DUPLICATE_ACTIVE_JOB`: Identical domain batch is already `queued` or `running`.
- `422 VALIDATION_ERROR` / `400 DOMAIN_VALIDATION_ERROR`: Invalid payload or zero valid public domains.
- `429 JOB_QUEUE_FULL`: Active queue reached `MAX_CONCURRENT_JOBS * 4`.
- `400 MISSING_API_CREDENTIALS`: Configured LLM provider lacks API key.

---

## 3. History, Companies & Analytics

| Method | Path | Query Parameters | Description |
| --- | --- | --- | --- |
| `GET` | `/api/history` | `page`, `page_size`, `domain`, `status`, `date_from`, `date_to`, `sort_by`, `sort_order` | Paginated job history |
| `GET` | `/api/history/{job_id}` | — | Full persisted job detail |
| `GET` | `/api/companies/{result_id}` | — | Stored company intelligence, emails, leadership, sources, trace, warnings |
| `GET` | `/api/analytics` | `date_from`, `date_to` | Real SQLite-backed aggregate metrics, daily activity, provider/model usage |

---

## 4. SSE Event Types (`GET /api/research/{job_id}/events`)

Stages emitted:
`job_queued`, `job_started`, `domain_started`, `homepage_loaded`, `links_discovered`, `page_selected`, `page_crawled`, `content_cleaned`, `llm_extraction_started`, `llm_extraction_completed`, `additional_research_started`, `external_search_started`, `external_search_completed`, `evidence_verified`, `domain_completed`, `domain_failed`, `job_completed`, `job_failed`, `job_cancelled`.

Reconnection: pass `Last-Event-ID` header (native `EventSource`) or `?last_event_id=<n>` query parameter to replay missed events without duplicates. Streams emit `: heartbeat` comments every 15s when idle and close automatically after terminal job states.
