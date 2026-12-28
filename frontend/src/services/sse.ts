import type { SSEProgressEvent } from "../types/intelligence";
import { API_BASE_URL } from "./api";

const SSE_STAGES = [
  "job_queued",
  "job_started",
  "domain_started",
  "homepage_loaded",
  "links_discovered",
  "page_selected",
  "page_crawled",
  "content_cleaned",
  "llm_extraction_started",
  "llm_extraction_completed",
  "additional_research_started",
  "external_search_started",
  "external_search_completed",
  "evidence_verified",
  "domain_completed",
  "domain_failed",
  "job_completed",
  "job_failed",
  "job_cancelled",
] as const;

const TERMINAL_STAGES = new Set(["job_completed", "job_failed", "job_cancelled"]);

export interface SSEConnectionOptions {
  lastEventId?: number;
  minAttempt?: number;
  onEvent: (event: SSEProgressEvent) => void;
  onError?: (err: Event) => void;
  onClose?: () => void;
}

export interface SSEConnectionHandle {
  close: () => void;
}

/**
 * Subscribe to real-time SSE research progress events with automatic deduplication,
 * retry attempt awareness, and clean browser teardown.
 * Browser disconnection does not cancel the backend job.
 */
export function connectResearchEvents(
  jobId: string,
  options: SSEConnectionOptions,
): SSEConnectionHandle {
  let lastSeenId = options.lastEventId ?? 0;
  const minAttempt = options.minAttempt ?? 1;
  let highestAttempt = minAttempt;
  let closed = false;

  const params = new URLSearchParams();
  if (lastSeenId > 0) {
    params.set("last_event_id", String(lastSeenId));
  }
  if (minAttempt > 1) {
    params.set("min_attempt", String(minAttempt));
  }
  const qs = params.toString();
  const url = `${API_BASE_URL}/research/${encodeURIComponent(jobId)}/events${qs ? `?${qs}` : ""}`;
  const source = new EventSource(url);

  const handleMessage = (rawEvent: MessageEvent<string>) => {
    if (closed) return;
    try {
      const parsed = JSON.parse(rawEvent.data) as SSEProgressEvent;
      const evAttempt = parsed.attempt_number ?? 1;
      if (evAttempt < minAttempt) {
        return;
      }
      if (parsed.event_id <= lastSeenId) {
        return;
      }
      lastSeenId = parsed.event_id;
      if (evAttempt > highestAttempt) {
        highestAttempt = evAttempt;
      }
      options.onEvent(parsed);
      if (TERMINAL_STAGES.has(parsed.stage) && evAttempt >= highestAttempt) {
        close();
      }
    } catch {
      // Ignore malformed event frames.
    }
  };

  for (const stage of SSE_STAGES) {
    source.addEventListener(stage, handleMessage as EventListener);
  }
  source.onmessage = handleMessage;

  source.onerror = (err) => {
    if (closed) return;
    options.onError?.(err);
  };

  const close = () => {
    if (closed) return;
    closed = true;
    source.close();
    options.onClose?.();
  };

  return { close };
}
