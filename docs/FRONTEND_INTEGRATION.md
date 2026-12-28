# LeadScope — Frontend Integration Guide (Phase 7 Contract)

This document defines the typed API and SSE contract prepared in Phase 6 for the Phase 7 React dashboard.

---

## 1. Base URL & Development Proxy

- Centralized in [`frontend/src/services/api.ts`](file:///d:/myproject/SoftwareBrio_assisment/frontend/src/services/api.ts):
  ```ts
  export const API_BASE_URL =
    (import.meta.env.VITE_API_BASE_URL as string | undefined)?.replace(/\/+$/, "") || "/api";
  ```
- In local Vite development (`http://127.0.0.1:5173`), `/api` proxies to `http://127.0.0.1:8000` (configured in `vite.config.ts`). Set `VITE_API_BASE_URL` when hosting separately.

---

## 2. Typed Client & Schemas

- **TypeScript Interfaces:** [`frontend/src/types/intelligence.ts`](file:///d:/myproject/SoftwareBrio_assisment/frontend/src/types/intelligence.ts) mirrors all Pydantic v2 schemas (`ResearchCreateRequest`, `ResearchAcceptedResponse`, `JobDetailResponse`, `JobResultsResponse`, `CompanyDetailResponse`, `HistoryListResponse`, `AnalyticsResponse`, `SSEProgressEvent`, `StructuredError`).
- **API Client:** [`frontend/src/services/api.ts`](file:///d:/myproject/SoftwareBrio_assisment/frontend/src/services/api.ts) exposes:
  - `fetchHealth()`, `fetchConfigStatus()`
  - `createResearchJob(payload)`, `fetchResearchJob(jobId)`, `fetchResearchResults(jobId)`
  - `cancelResearchJob(jobId)`, `retryResearchJob(jobId)`
  - `fetchHistory(query)`, `fetchHistoryDetail(jobId)`
  - `fetchCompanyDetail(resultId)`
  - `fetchAnalytics(dateFrom?, dateTo?)`
  - `getExportJsonUrl(jobId)`, `getExportCsvUrl(jobId)`
- **Errors:** Non-2xx responses throw `ApiError(status, payload)` containing `errorCode` and `details`.

---

## 3. Real-Time SSE & Polling Fallback

- **SSE Client:** [`frontend/src/services/sse.ts`](file:///d:/myproject/SoftwareBrio_assisment/frontend/src/services/sse.ts) provides `connectResearchEvents(jobId, { lastEventId, onEvent, onError, onClose })`.
  - Automatically tracks `lastSeenId` to ignore duplicate frames on reconnect.
  - Automatically closes `EventSource` on `job_completed`, `job_failed`, or `job_cancelled`.
  - Always call `handle.close()` in React `useEffect` cleanup; closing the browser stream does **not** cancel the backend job.
- **Polling Fallback:** If SSE disconnects or is unavailable, poll `fetchResearchJob(jobId)` every 2–3s until `status` is terminal (`completed`, `partial_failure`, `failed`, `cancelled`, `interrupted`).

---

## 4. Visual Design Tokens

Phase 6 preserves the editorial design tokens in [`frontend/src/styles/tokens.css`](file:///d:/myproject/SoftwareBrio_assisment/frontend/src/styles/tokens.css) (Sage Green `#81998E`, Deep Forest `#304D45`, Dusty Rose `#D2B6B3`, Warm Ivory `#F8F5F2`, Dark Teal `#203E45`, Soft Sand `#E7DDD1`, Charcoal `#24332F`, Muted Grey `#687772`). Phase 7 will build the visual pages on top of this contract.
