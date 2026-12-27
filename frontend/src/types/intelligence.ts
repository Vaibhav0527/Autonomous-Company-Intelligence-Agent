export type FieldAvailability = "available" | "confirmed_empty" | "unavailable";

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

export interface StructuredError {
  error_code: string;
  message: string;
  stage?: string | null;
  domain?: string | null;
  retryable: boolean;
  details: Record<string, unknown>;
  timestamp: string;
}
