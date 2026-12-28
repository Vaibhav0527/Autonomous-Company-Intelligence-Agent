export type FieldAvailability = "available" | "confirmed_empty" | "unavailable";

export type JobStatus =
  | "pending"
  | "queued"
  | "running"
  | "completed"
  | "partial_failure"
  | "failed"
  | "cancelled"
  | "interrupted";

export type DomainStatus =
  | "pending"
  | "discovering"
  | "crawling"
  | "extracting"
  | "completed"
  | "failed";

export type PageCategory =
  | "home"
  | "about"
  | "team"
  | "contact"
  | "pricing"
  | "product"
  | "customers"
  | "careers"
  | "blog"
  | "other";

export interface StructuredError {
  error_code: string;
  message: string;
  stage?: string | null;
  domain?: string | null;
  retryable: boolean;
  details: Record<string, unknown>;
  timestamp: string;
}

export interface TokenUsage {
  provider?: string | null;
  model?: string | null;
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  llm_requests: number;
  search_requests: number;
  estimated_cost_usd?: number | null;
  estimated_search_cost_usd?: number | null;
  currency: string;
  pricing_source?: string | null;
}

export interface SourceEvidence {
  url: string;
  page_category: PageCategory;
  field_name: string;
  excerpt?: string | null;
  source_type: string;
}

export interface LeadershipMember {
  name: string;
  role?: string | null;
  linkedin_url?: string | null;
  source_url?: string | null;
}

export interface ContactInformation {
  emails: string[];
  emails_availability: FieldAvailability;
  contact_page_url?: string | null;
}

export interface CompanyIntelligence {
  company_name?: string | null;
  domain: string;
  company_overview?: string | null;
  target_audience_icp?: string | null;
  contact_info?: ContactInformation | null;
  leadership: LeadershipMember[];
  leadership_availability: FieldAvailability;
  confidence_score: number;
  extraction_status: "complete" | "incomplete" | "unavailable";
  sources: SourceEvidence[];
}

export interface ResearchResult {
  domain: string;
  status: DomainStatus;
  intelligence?: CompanyIntelligence | null;
  pages_discovered: number;
  pages_crawled: number;
  pages_visited: number;
  duration_ms: number;
  token_usage: TokenUsage;
  execution_trace: Array<Record<string, unknown>>;
  error?: StructuredError | null;
  started_at?: string | null;
  completed_at?: string | null;
}

export interface HealthResponse {
  status: string;
  app_name: string;
  version: string;
  environment: string;
  database: string;
  llm_provider: string;
  llm_configured: boolean;
  tavily_configured: boolean;
  timestamp: string;
}

export interface ConfigStatusResponse {
  status: string;
  app_name: string;
  version: string;
  environment: string;
  database: string;
  browser_available: boolean;
  llm_provider: string;
  llm_model: string;
  llm_configured: boolean;
  tavily_configured: boolean;
  limits: Record<string, number | boolean>;
}

export interface ResearchCreateRequest {
  domains: string[];
  max_pages_per_domain?: number;
  enable_external_search?: boolean;
}

export interface ResearchAcceptedResponse {
  job_id: string;
  status: JobStatus;
  total_domains: number;
  domains: string[];
}

export interface JobSummary {
  job_id: string;
  status: JobStatus;
  domains: string[];
  total_domains: number;
  completed_domains: number;
  current_attempt: number;
  retry_count: number;
  max_pages_per_domain: number;
  enable_external_search: boolean;
  total_token_usage: TokenUsage;
  error?: StructuredError | null;
  created_at: string;
  started_at?: string | null;
  updated_at: string;
  completed_at?: string | null;
}

export interface JobDetailResponse extends JobSummary {
  results: ResearchResult[];
}

export interface JobResultsItem {
  result_id: number;
  result: ResearchResult;
}

export interface JobResultsResponse {
  job_id: string;
  status: JobStatus;
  total_domains: number;
  completed_domains: number;
  total_token_usage: TokenUsage;
  results: JobResultsItem[];
}

export interface HistoryListResponse {
  items: JobSummary[];
  total: number;
  page: number;
  page_size: number;
}

export interface CompanyDetailResponse {
  result_id: number;
  job_id: string;
  domain: string;
  status: DomainStatus;
  company_name?: string | null;
  company_overview?: string | null;
  target_audience_icp?: string | null;
  emails: string[];
  leadership: LeadershipMember[];
  linkedin_profiles: string[];
  sources: SourceEvidence[];
  confidence_score: number;
  confidence_breakdown?: Record<string, number> | null;
  extraction_status: string;
  pages_discovered: number;
  pages_crawled: number;
  pages_visited: number;
  duration_ms: number;
  token_usage: TokenUsage;
  execution_trace: Array<Record<string, unknown>>;
  warnings: string[];
  intelligence?: CompanyIntelligence | null;
  error?: StructuredError | null;
  created_at: string;
  started_at?: string | null;
  updated_at: string;
  completed_at?: string | null;
}

export interface DailyActivityPoint {
  date: string;
  jobs: number;
  companies: number;
}

export interface ProviderModelUsagePoint {
  provider?: string | null;
  model?: string | null;
  requests: number;
  total_tokens: number;
}

export interface AnalyticsResponse {
  total_jobs: number;
  total_companies: number;
  successful_domains: number;
  failed_domains: number;
  cancelled_domains: number;
  interrupted_jobs: number;
  partial_enrichment_domains: number;
  retried_executions: number;
  success_rate: number;
  average_confidence: number;
  average_duration_ms: number;
  total_pages_crawled: number;
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  llm_requests: number;
  search_requests: number;
  estimated_llm_cost_usd?: number | null;
  estimated_search_cost_usd?: number | null;
  currency: string;
  daily_activity: DailyActivityPoint[];
  provider_model_usage: ProviderModelUsagePoint[];
}

export interface SSEProgressEvent {
  event_id: number;
  job_id: string;
  attempt_number: number;
  domain?: string | null;
  stage: string;
  message: string;
  pages_visited: number;
  completed_domains: number;
  total_domains: number;
  timestamp: string;
}
