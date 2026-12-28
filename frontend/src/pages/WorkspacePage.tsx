import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { motion } from "framer-motion";
import { ArrowRight, Ban, Play, RefreshCw, RotateCcw } from "lucide-react";

import {
  ApiError,
  cancelResearchJob,
  createResearchJob,
  fetchHistory,
  fetchResearchJob,
  retryResearchJob,
} from "../services/api";
import { connectResearchEvents } from "../services/sse";
import type { JobDetailResponse, SSEProgressEvent } from "../types/intelligence";
import {
  MAX_PAGES_PER_DOMAIN,
  MIN_PAGES_PER_DOMAIN,
  SAMPLE_DOMAINS,
  clampMaxPages,
  formatCostUsd,
  formatDurationMs,
  formatTimestamp,
  loadWorkspacePrefs,
  parseDomainsInput,
} from "../utils/format";
import { StatusBadge } from "../components/StatusBadge";

const TERMINAL_STATUSES = new Set([
  "completed",
  "partial_failure",
  "failed",
  "cancelled",
  "interrupted",
]);

interface WorkspacePageProps {
  activeJobId: string | null;
  onSelectJob: (jobId: string) => void;
  onOpenResults: (jobId: string) => void;
  onOpenHistory: () => void;
}

export function WorkspacePage({
  activeJobId,
  onSelectJob,
  onOpenResults,
  onOpenHistory,
}: WorkspacePageProps) {
  const prefs = loadWorkspacePrefs();
  const [rawInput, setRawInput] = useState("");
  const [maxPages, setMaxPages] = useState(prefs.defaultMaxPages);
  const [enableSearch, setEnableSearch] = useState(prefs.defaultExternalSearch);
  const [submitting, setSubmitting] = useState(false);
  const [actionBusy, setActionBusy] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [loadError, setLoadError] = useState<{ code: string; message: string } | null>(null);
  const [loadingJob, setLoadingJob] = useState(false);

  const [detail, setJob] = useState<JobDetailResponse | null>(null);
  const [events, setEvents] = useState<SSEProgressEvent[]>([]);
  const [sseState, setSseState] = useState<"idle" | "live" | "closed">("idle");
  const job = detail?.job_id === activeJobId ? detail : null;
  const reading = useRef(false);
  const mutating = useRef(false);
  const activeRequestRef = useRef(0);

  const parsed = parseDomainsInput(rawInput);

  // Load latest job if none selected yet.
  useEffect(() => {
    if (activeJobId) return;
    let active = true;
    fetchHistory({ page: 1, page_size: 1 })
      .then((res) => {
        if (active && res.items.length > 0) {
          onSelectJob(res.items[0].job_id);
        }
      })
      .catch(() => {});
    return () => { active = false; };
  }, [activeJobId, onSelectJob]);

  // A job switch or mutation invalidates any outstanding status read.
  const refreshJob = useCallback(async () => {
    if (!activeJobId || reading.current || mutating.current) return;
    const seq = activeRequestRef.current;
    reading.current = true;
    try {
      const latest = await fetchResearchJob(activeJobId);
      if (seq !== activeRequestRef.current) return;
      setLoadError(null);
      setJob(latest);
    } catch (err) {
      if (seq !== activeRequestRef.current) return;
      setJob(null);
      setLoadError({
        code: err instanceof ApiError ? err.errorCode : "NETWORK_ERROR",
        message: err instanceof ApiError ? err.message : "Unable to load research job from backend.",
      });
    } finally {
      if (seq === activeRequestRef.current) {
        reading.current = false;
        setLoadingJob(false);
      }
    }
  }, [activeJobId]);

  useEffect(() => {
    setJob(null);
    setEvents([]);
    setErrorMsg(null);
    setLoadError(null);
    setActionBusy(false);
    setLoadingJob(Boolean(activeJobId));
    void refreshJob();
    return () => {
      activeRequestRef.current += 1;
      reading.current = false;
      mutating.current = false;
    };
  }, [activeJobId, refreshJob]);

  // A successful load, manual recovery or retry starts the same tracking lifecycle.
  const isActive = job ? !TERMINAL_STATUSES.has(job.status) : false;
  const attempt = job?.current_attempt;
  useEffect(() => {
    if (!activeJobId || !isActive || attempt === undefined) {
      setSseState(attempt === undefined ? "idle" : "closed");
      return;
    }

    let active = true;
    setEvents([]);
    setSseState("live");
    const stream = connectResearchEvents(activeJobId, {
      minAttempt: attempt,
      onEvent: (ev) => {
        if (!active) return;
        setSseState("live");
        setEvents((prev) => [...prev, ev]);
        if (["domain_completed", "domain_failed", "job_completed", "job_failed", "job_cancelled"].includes(ev.stage)) {
          void refreshJob();
        }
      },
      onError: () => { if (active) setSseState("closed"); },
      onClose: () => { if (active) setSseState("closed"); },
    });
    const timer = window.setInterval(refreshJob, 2500);
    return () => {
      active = false;
      window.clearInterval(timer);
      stream.close();
    };
  }, [activeJobId, isActive, attempt, refreshJob]);

  const handleCreate = async (e: FormEvent) => {
    e.preventDefault();
    setErrorMsg(null);
    if (parsed.valid.length === 0) {
      setErrorMsg("Enter at least one valid public domain.");
      return;
    }
    setSubmitting(true);
    try {
      const safeMaxPages = clampMaxPages(maxPages);
      setMaxPages(safeMaxPages);
      const res = await createResearchJob({
        domains: parsed.valid,
        max_pages_per_domain: safeMaxPages,
        enable_external_search: enableSearch,
      });
      setRawInput("");
      onSelectJob(res.job_id);
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "Failed to start research job.");
    } finally {
      setSubmitting(false);
    }
  };

  const handleAction = async (action: "cancel" | "retry") => {
    if (!job || mutating.current) return;
    const seq = ++activeRequestRef.current;
    reading.current = false;
    mutating.current = true;
    setActionBusy(true);
    setErrorMsg(null);
    try {
      const update = action === "cancel" ? cancelResearchJob : retryResearchJob;
      const updated = await update(job.job_id);
      if (seq === activeRequestRef.current) setJob(updated);
    } catch (err) {
      if (seq === activeRequestRef.current) {
        setErrorMsg(err instanceof ApiError ? err.message : `Failed to ${action} job.`);
      }
    } finally {
      if (seq === activeRequestRef.current) {
        mutating.current = false;
        setActionBusy(false);
      }
    }
  };

  const hasFailed = job ? job.results.some((r) => r.status === "failed") : false;
  const progressPct =
    job && job.total_domains > 0
      ? Math.round((job.completed_domains / job.total_domains) * 100)
      : 0;

  return (
    <motion.div
      initial={{ opacity: 0, y: 6 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.18, ease: "easeOut" }}
      className="space-y-6"
    >
      <div className="flex flex-wrap items-end justify-between gap-4 border-b ls-hairline pb-4">
        <div>
          <span className="font-mono text-[11px] uppercase tracking-[0.16em] text-muted">
            Execution Workspace
          </span>
          <h1 className="font-serif text-3xl text-forest sm:text-4xl">
            Live Research Pipeline
          </h1>
        </div>
        {job && (
          <div className="flex flex-wrap items-center gap-2">
            {isActive && (
              <button
                type="button"
                onClick={() => void handleAction("cancel")}
                disabled={actionBusy}
                className="inline-flex items-center gap-1.5 rounded-[2px] border border-charcoal/30 bg-rose/40 px-3 py-1.5 text-xs font-medium text-charcoal hover:bg-rose/60 disabled:opacity-50"
              >
                <Ban className="h-3.5 w-3.5" aria-hidden="true" />
                Cancel Job
              </button>
            )}
            {!isActive && hasFailed && (
              <button
                type="button"
                onClick={() => void handleAction("retry")}
                disabled={actionBusy}
                className="inline-flex items-center gap-1.5 rounded-[2px] border border-teal/30 bg-sand px-3 py-1.5 text-xs font-medium text-charcoal hover:bg-sand/70 disabled:opacity-50"
              >
                <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
                Retry Failed
              </button>
            )}
            <button
              type="button"
              onClick={() => onOpenResults(job.job_id)}
              className="inline-flex items-center gap-1.5 rounded-[2px] bg-teal px-3 py-1.5 text-xs font-medium text-ivory hover:bg-forest"
            >
              <span>View Results</span>
              <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
            </button>
          </div>
        )}
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        {/* Left: New Batch Submission */}
        <section className="lg:col-span-4 rounded-[4px] border ls-hairline bg-[#FBF9F6] p-5">
          <div className="flex items-center justify-between border-b ls-hairline pb-2.5">
            <h2 className="font-serif text-xl text-forest">New Research Batch</h2>
            <button
              type="button"
              onClick={() => setRawInput(SAMPLE_DOMAINS.join("\n"))}
              className="font-mono text-[11px] text-teal hover:underline"
            >
              Load samples
            </button>
          </div>

          <form onSubmit={handleCreate} className="mt-4 space-y-3.5">
            <div>
              <label
                htmlFor="ws-domains"
                className="block text-xs font-medium text-charcoal mb-1"
              >
                Domains (one per line or comma-separated)
              </label>
              <textarea
                id="ws-domains"
                rows={4}
                value={rawInput}
                onChange={(e) => setRawInput(e.target.value)}
                placeholder={"postman.com\nsupabase.com\nvapi.ai"}
                className="w-full rounded-[2px] border ls-hairline bg-ivory p-2.5 font-mono text-xs text-charcoal focus:border-teal focus:outline-none"
              />
            </div>

            {parsed.duplicatesRemoved > 0 && (
              <p className="font-mono text-[11px] text-muted">
                Deduplicated {parsed.duplicatesRemoved} duplicate domain(s).
              </p>
            )}
            {parsed.invalid.length > 0 && (
              <p className="rounded-[2px] bg-rose/35 px-2.5 py-1.5 font-mono text-[11px] text-charcoal">
                Invalid/unsafe: {parsed.invalid.join(", ")}
              </p>
            )}

            <div className="grid grid-cols-2 gap-3 text-xs">
              <label className="block">
                <span className="text-muted">Max pages/domain</span>
                <input
                  type="number"
                  min={MIN_PAGES_PER_DOMAIN}
                  max={MAX_PAGES_PER_DOMAIN}
                  value={maxPages}
                  onChange={(e) => setMaxPages(Number(e.target.value))}
                  onBlur={() => setMaxPages((v) => clampMaxPages(v))}
                  className="mt-1 w-full rounded-[2px] border ls-hairline bg-ivory px-2.5 py-1.5 font-mono text-xs text-charcoal"
                />
              </label>
              <label className="flex items-end gap-2 pb-1.5 cursor-pointer">
                <input
                  type="checkbox"
                  checked={enableSearch}
                  onChange={(e) => setEnableSearch(e.target.checked)}
                  className="h-3.5 w-3.5 accent-teal"
                />
                <span>Tavily search</span>
              </label>
            </div>

            <button
              type="submit"
              disabled={submitting}
              className="w-full inline-flex items-center justify-center gap-2 rounded-[2px] bg-teal px-4 py-2 text-xs font-medium text-ivory hover:bg-forest disabled:opacity-60"
            >
              <Play className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{submitting ? "Queueing…" : "Start Research Job"}</span>
            </button>

            {errorMsg && (
              <p
                role="alert"
                className="rounded-[2px] border border-charcoal/25 bg-rose/40 px-3 py-2 text-xs text-charcoal"
              >
                {errorMsg}
              </p>
            )}
          </form>
        </section>

        {/* Right: Active Job Progress + Live SSE Stream */}
        <section className="lg:col-span-8 space-y-5">
          {loadError ? (
            <div
              role="alert"
              className="rounded-[4px] border border-charcoal/25 bg-rose/35 p-6 space-y-4"
            >
              <div>
                <span className="font-mono text-[11px] uppercase tracking-wider text-charcoal/80">
                  {loadError.code}
                </span>
                <h2 className="mt-1 font-serif text-2xl text-charcoal">
                  Unable to load research job
                </h2>
                <p className="mt-1 text-sm text-charcoal/85">{loadError.message}</p>
              </div>
              <div className="flex flex-wrap items-center gap-3">
                {activeJobId && (
                  <button
                    type="button"
                    onClick={() => { setLoadError(null); setLoadingJob(true); void refreshJob(); }}
                    className="inline-flex items-center gap-1.5 rounded-[2px] bg-teal px-3.5 py-1.5 text-xs font-medium text-ivory hover:bg-forest"
                  >
                    <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
                    Retry Load
                  </button>
                )}
                <button
                  type="button"
                  onClick={onOpenHistory}
                  className="inline-flex items-center gap-1.5 rounded-[2px] border border-charcoal/25 bg-ivory px-3.5 py-1.5 text-xs font-medium text-charcoal hover:bg-sand/60"
                >
                  Return to History
                </button>
              </div>
            </div>
          ) : loadingJob && !job ? (
            <div className="rounded-[4px] border ls-hairline bg-[#FBF9F6] p-8 text-center text-sm text-muted">
              Loading research job…
            </div>
          ) : !job ? (
            <div className="rounded-[4px] border ls-hairline bg-[#FBF9F6] p-8 text-center">
              <p className="font-serif text-2xl text-forest">No active job selected</p>
              <p className="mt-1 text-sm text-muted">
                Submit company domains on the left or pick a previous run from History.
              </p>
            </div>
          ) : (
            <>
              {/* Job Summary & Progress Bar */}
              <div className="rounded-[4px] border ls-hairline bg-[#FBF9F6] p-5">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div className="flex flex-wrap items-center gap-3">
                    <StatusBadge status={job.status} />
                    <span className="font-mono text-xs text-muted">
                      Job {job.job_id.slice(0, 8)} · Attempt {job.current_attempt}
                    </span>
                  </div>
                  <div className="flex items-center gap-3 font-mono text-xs text-muted">
                    <span>
                      SSE:{" "}
                      <strong className="text-charcoal">
                        {sseState === "live" ? "Streaming" : sseState === "closed" ? "Closed" : "Idle"}
                      </strong>
                    </span>
                    <button
                      type="button"
                      onClick={() => void refreshJob()}
                      disabled={actionBusy}
                      className="inline-flex items-center gap-1 rounded-[2px] border ls-hairline px-2 py-1 text-[11px] text-charcoal hover:bg-sand/60"
                      aria-label="Refresh job status"
                    >
                      <RefreshCw className="h-3 w-3" aria-hidden="true" />
                      Refresh
                    </button>
                  </div>
                </div>

                <div className="mt-4">
                  <div className="mb-1.5 flex items-center justify-between font-mono text-xs">
                    <span className="text-charcoal">
                      {job.completed_domains} of {job.total_domains} domains finalized
                    </span>
                    <span className="ls-tabular text-forest">{progressPct}%</span>
                  </div>
                  <div className="h-2 w-full overflow-hidden rounded-[2px] bg-sand">
                    <div
                      className="h-full bg-forest transition-all duration-300"
                      style={{ width: `${progressPct}%` }}
                    />
                  </div>
                </div>

                <div className="mt-4 grid grid-cols-2 gap-3 border-t ls-hairline pt-3 sm:grid-cols-4 font-mono text-xs">
                  <div>
                    <span className="block text-[10px] uppercase text-muted">Tokens</span>
                    <span className="ls-tabular text-charcoal">
                      {job.total_token_usage.total_tokens.toLocaleString()}
                    </span>
                  </div>
                  <div>
                    <span className="block text-[10px] uppercase text-muted">LLM Calls</span>
                    <span className="ls-tabular text-charcoal">
                      {job.total_token_usage.llm_requests}
                    </span>
                  </div>
                  <div>
                    <span className="block text-[10px] uppercase text-muted">Tavily Calls</span>
                    <span className="ls-tabular text-charcoal">
                      {job.total_token_usage.search_requests}
                    </span>
                  </div>
                  <div>
                    <span className="block text-[10px] uppercase text-muted">Est. LLM Cost</span>
                    <span className="ls-tabular text-charcoal">
                      {formatCostUsd(job.total_token_usage.estimated_cost_usd)}
                    </span>
                  </div>
                </div>
              </div>

              {/* Per-Domain Status Table */}
              <div className="rounded-[4px] border ls-hairline bg-[#FBF9F6] overflow-hidden">
                <div className="border-b ls-hairline bg-sand/60 px-4 py-2.5">
                  <h3 className="font-sans text-xs font-semibold uppercase tracking-wider text-charcoal">
                    Per-Company Execution Status
                  </h3>
                </div>
                <div className="divide-y ls-hairline">
                  {job.results.map((res) => (
                    <div
                      key={res.domain}
                      className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 text-xs"
                    >
                      <div className="min-w-0 space-y-0.5">
                        <div className="flex items-center gap-2.5">
                          <span className="font-mono font-medium text-charcoal">{res.domain}</span>
                          <StatusBadge status={res.status} />
                        </div>
                        {res.error && (
                          <p className="font-mono text-[11px] text-charcoal/80">
                            {res.error.error_code}: {res.error.message}
                          </p>
                        )}
                      </div>
                      <div className="flex items-center gap-4 font-mono text-[11px] text-muted ls-tabular">
                        <span>{res.pages_visited} pages</span>
                        <span>{res.token_usage.total_tokens.toLocaleString()} tok</span>
                        <span>{formatDurationMs(res.duration_ms)}</span>
                      </div>
                    </div>
                  ))}
                </div>
              </div>

              {/* Live SSE Activity Feed */}
              <div className="rounded-[4px] border ls-hairline bg-[#FBF9F6] overflow-hidden">
                <div className="flex items-center justify-between border-b ls-hairline bg-sand/60 px-4 py-2.5">
                  <h3 className="font-sans text-xs font-semibold uppercase tracking-wider text-charcoal">
                    Real-Time Agent Activity ({events.length})
                  </h3>
                  <span className="font-mono text-[10px] text-muted">SSE Stream</span>
                </div>
                <div
                  aria-live="polite"
                  className="max-h-64 overflow-y-auto divide-y ls-hairline font-mono text-[11px]"
                >
                  {events.length === 0 ? (
                    <p className="p-4 text-muted">
                      {isActive
                        ? "Waiting for agent events…"
                        : "Job already completed; inspect Results or History for full trace."}
                    </p>
                  ) : (
                    [...events].reverse().map((ev) => (
                      <div
                        key={ev.event_id}
                        className="flex flex-wrap items-baseline justify-between gap-2 px-4 py-2"
                      >
                        <div className="flex items-baseline gap-2 min-w-0">
                          <span className="text-muted">#{ev.event_id}</span>
                          <span className="rounded-[2px] bg-sage/20 px-1.5 py-0.5 text-[10px] text-forest">
                            {ev.stage}
                          </span>
                          {ev.domain && (
                            <span className="font-medium text-teal">{ev.domain}</span>
                          )}
                          <span className="text-charcoal truncate">{ev.message}</span>
                        </div>
                        <span className="text-[10px] text-muted shrink-0">
                          {formatTimestamp(ev.timestamp)}
                        </span>
                      </div>
                    ))
                  )}
                </div>
              </div>
            </>
          )}
        </section>
      </div>
    </motion.div>
  );
}
