import type {
  AnalyticsResponse,
  CompanyDetailResponse,
  ConfigStatusResponse,
  HealthResponse,
  HistoryListResponse,
  JobDetailResponse,
  JobResultsResponse,
  ResearchAcceptedResponse,
  ResearchCreateRequest,
  StructuredError,
} from "../types/intelligence";

export const API_BASE_URL: string =
  (import.meta.env.VITE_API_BASE_URL as string | undefined)?.replace(/\/+$/, "") || "/api";

export class ApiError extends Error {
  readonly status: number;
  readonly errorCode: string;
  readonly details?: Record<string, unknown>;

  constructor(status: number, payload: Partial<StructuredError> & { message?: string }) {
    super(payload.message || `API request failed with status ${status}`);
    this.name = "ApiError";
    this.status = status;
    this.errorCode = payload.error_code || "API_ERROR";
    this.details = payload.details;
  }
}

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE_URL}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers ?? {}),
    },
  });
  if (!response.ok) {
    let errPayload: Partial<StructuredError> = {};
    try {
      errPayload = (await response.json()) as Partial<StructuredError>;
    } catch {
      // Ignore non-JSON error bodies.
    }
    throw new ApiError(response.status, errPayload);
  }
  return (await response.json()) as T;
}

export function fetchHealth(): Promise<HealthResponse> {
  return requestJson<HealthResponse>("/health");
}

export function fetchConfigStatus(): Promise<ConfigStatusResponse> {
  return requestJson<ConfigStatusResponse>("/config/status");
}

export function createResearchJob(
  payload: ResearchCreateRequest,
): Promise<ResearchAcceptedResponse> {
  return requestJson<ResearchAcceptedResponse>("/research", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function fetchResearchJob(jobId: string): Promise<JobDetailResponse> {
  return requestJson<JobDetailResponse>(`/research/${encodeURIComponent(jobId)}`);
}

export function fetchResearchResults(jobId: string): Promise<JobResultsResponse> {
  return requestJson<JobResultsResponse>(`/research/${encodeURIComponent(jobId)}/results`);
}

export function cancelResearchJob(jobId: string): Promise<JobDetailResponse> {
  return requestJson<JobDetailResponse>(`/research/${encodeURIComponent(jobId)}/cancel`, {
    method: "POST",
  });
}

export function retryResearchJob(jobId: string): Promise<JobDetailResponse> {
  return requestJson<JobDetailResponse>(`/research/${encodeURIComponent(jobId)}/retry`, {
    method: "POST",
  });
}

export interface HistoryQuery {
  page?: number;
  page_size?: number;
  domain?: string;
  status?: string;
  date_from?: string;
  date_to?: string;
  sort_by?: "created_at" | "updated_at" | "status";
  sort_order?: "asc" | "desc";
}

export function fetchHistory(query: HistoryQuery = {}): Promise<HistoryListResponse> {
  const params = new URLSearchParams();
  Object.entries(query).forEach(([key, value]) => {
    if (value !== undefined && value !== "") {
      params.set(key, String(value));
    }
  });
  const qs = params.toString();
  return requestJson<HistoryListResponse>(qs ? `/history?${qs}` : "/history");
}

export function fetchHistoryDetail(jobId: string): Promise<JobDetailResponse> {
  return requestJson<JobDetailResponse>(`/history/${encodeURIComponent(jobId)}`);
}

export function fetchCompanyDetail(resultId: number): Promise<CompanyDetailResponse> {
  return requestJson<CompanyDetailResponse>(`/companies/${resultId}`);
}

export function fetchAnalytics(dateFrom?: string, dateTo?: string): Promise<AnalyticsResponse> {
  const params = new URLSearchParams();
  if (dateFrom) params.set("date_from", dateFrom);
  if (dateTo) params.set("date_to", dateTo);
  const qs = params.toString();
  return requestJson<AnalyticsResponse>(qs ? `/analytics?${qs}` : "/analytics");
}

export function getExportJsonUrl(jobId: string): string {
  return `${API_BASE_URL}/research/${encodeURIComponent(jobId)}/export/json`;
}

export function getExportCsvUrl(jobId: string): string {
  return `${API_BASE_URL}/research/${encodeURIComponent(jobId)}/export/csv`;
}
