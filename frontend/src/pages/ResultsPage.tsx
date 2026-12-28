import { useEffect, useMemo, useRef, useState } from "react";
import { motion } from "framer-motion";
import { ArrowUpDown, Download, ExternalLink, RotateCcw, Search } from "lucide-react";

import {
  ApiError,
  fetchHistory,
  fetchResearchResults,
  getExportCsvUrl,
  getExportJsonUrl,
  retryResearchJob,
} from "../services/api";
import type { JobResultsResponse, JobSummary } from "../types/intelligence";
import {
  formatConfidence,
  formatCostUsd,
  formatDurationMs,
} from "../utils/format";
import { StatusBadge } from "../components/StatusBadge";

interface ResultsPageProps {
  selectedJobId: string | null;
  onSelectJob: (jobId: string) => void;
  onOpenCompany: (resultId: number) => void;
  onOpenWorkspace: (jobId: string) => void;
}

type SortField = "domain" | "status" | "confidence" | "pages" | "tokens" | "duration";

export function ResultsPage({
  selectedJobId,
  onSelectJob,
  onOpenCompany,
  onOpenWorkspace,
}: ResultsPageProps) {
  const [jobs, setJobs] = useState<JobSummary[]>([]);
  const [resultsData, setResultsData] = useState<JobResultsResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [reload, setReload] = useState(0);
  const mounted = useRef(false);
  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);
  const [query, setQuery] = useState("");
  const [statusFilter, setStatusFilter] = useState<"all" | "completed" | "failed">("all");
  const [sortBy, setSortBy] = useState<SortField>("domain");
  const [sortAsc, setSortAsc] = useState(true);

  useEffect(() => {
    let active = true;
    fetchHistory({ page: 1, page_size: 20 })
      .then((res) => {
        if (!active) return;
        setJobs(res.items);
        if (!selectedJobId && res.items.length > 0) {
          onSelectJob(res.items[0].job_id);
        } else if (!selectedJobId) {
          setLoading(false);
        }
      })
      .catch(() => {
        if (active && !selectedJobId) {
          setErrorMsg("Unable to load research history.");
          setLoading(false);
        }
      });
    return () => {
      active = false;
    };
  }, [selectedJobId, onSelectJob, reload]);

  useEffect(() => {
    if (!selectedJobId) return;
    let active = true;
    setResultsData(null);
    setLoading(true);
    setErrorMsg(null);
    fetchResearchResults(selectedJobId)
      .then((res) => {
        if (active) setResultsData(res);
      })
      .catch((err) => {
        if (active) {
          setErrorMsg(err instanceof ApiError ? err.message : "Failed to load results.");
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [selectedJobId, reload]);

  const filteredItems = useMemo(() => {
    if (!resultsData) return [];
    const q = query.trim().toLowerCase();
    const list = resultsData.results.filter(({ result }) => {
      if (statusFilter !== "all" && result.status !== statusFilter) return false;
      if (!q) return true;
      const name = result.intelligence?.company_name?.toLowerCase() ?? "";
      return result.domain.toLowerCase().includes(q) || name.includes(q);
    });
    list.sort((a, b) => {
      const ra = a.result;
      const rb = b.result;
      let cmp = 0;
      if (sortBy === "domain") cmp = ra.domain.localeCompare(rb.domain);
      else if (sortBy === "status") cmp = ra.status.localeCompare(rb.status);
      else if (sortBy === "confidence")
        cmp =
          (ra.intelligence?.confidence_score ?? 0) -
          (rb.intelligence?.confidence_score ?? 0);
      else if (sortBy === "pages") cmp = ra.pages_visited - rb.pages_visited;
      else if (sortBy === "tokens")
        cmp = ra.token_usage.total_tokens - rb.token_usage.total_tokens;
      else if (sortBy === "duration") cmp = ra.duration_ms - rb.duration_ms;
      return sortAsc ? cmp : -cmp;
    });
    return list;
  }, [resultsData, query, statusFilter, sortBy, sortAsc]);

  const toggleSort = (field: SortField) => {
    if (sortBy === field) setSortAsc((p) => !p);
    else {
      setSortBy(field);
      setSortAsc(field === "domain" || field === "status");
    }
  };

  const handleRetry = async () => {
    if (!selectedJobId) return;
    try {
      await retryResearchJob(selectedJobId);
      if (mounted.current) onOpenWorkspace(selectedJobId);
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "Unable to retry failed domains.");
    }
  };

  return (
    <motion.div
      initial={{ opacity: 0, y: 6 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.18, ease: "easeOut" }}
      className="space-y-5"
    >
      <div className="flex flex-wrap items-end justify-between gap-4 border-b ls-hairline pb-4">
        <div>
          <span className="font-mono text-[11px] uppercase tracking-[0.16em] text-muted">
            Extracted Intelligence
          </span>
          <h1 className="font-serif text-3xl text-forest sm:text-4xl">Research Results</h1>
        </div>

        {selectedJobId && resultsData && (
          <div className="flex flex-wrap items-center gap-2">
            {resultsData.results.some((i) => i.result.status === "failed") &&
              resultsData.status !== "running" &&
              resultsData.status !== "queued" && (
                <button
                  type="button"
                  onClick={handleRetry}
                  className="inline-flex items-center gap-1.5 rounded-[2px] border border-charcoal/25 bg-sand px-3 py-1.5 text-xs font-medium text-charcoal hover:bg-sand/70"
                >
                  <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
                  Retry Failed
                </button>
              )}
            <a
              href={getExportJsonUrl(selectedJobId)}
              download
              className="inline-flex items-center gap-1.5 rounded-[2px] border ls-hairline bg-[#FBF9F6] px-3 py-1.5 font-mono text-xs text-charcoal hover:bg-sand/60"
            >
              <Download className="h-3.5 w-3.5" aria-hidden="true" />
              Export JSON
            </a>
            <a
              href={getExportCsvUrl(selectedJobId)}
              download
              className="inline-flex items-center gap-1.5 rounded-[2px] bg-teal px-3 py-1.5 font-mono text-xs text-ivory hover:bg-forest"
            >
              <Download className="h-3.5 w-3.5" aria-hidden="true" />
              Export CSV
            </a>
          </div>
        )}
      </div>

      {/* Filter Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-[4px] border ls-hairline bg-[#FBF9F6] p-3">
        <div className="flex flex-wrap items-center gap-3">
          <label className="text-xs text-muted">
            <span className="sr-only">Select research job</span>
            <select
              value={selectedJobId ?? ""}
              onChange={(e) => onSelectJob(e.target.value)}
              className="rounded-[2px] border ls-hairline bg-ivory px-2.5 py-1.5 font-mono text-xs text-charcoal"
            >
              {selectedJobId && !jobs.some((j) => j.job_id === selectedJobId) && (
                <option value={selectedJobId}>Job {selectedJobId.slice(0, 8)}</option>
              )}
              {!selectedJobId && jobs.length === 0 && <option value="">No jobs found</option>}
              {jobs.map((j) => (
                <option key={j.job_id} value={j.job_id}>
                  {j.job_id.slice(0, 8)} · {j.domains.join(", ")} ({j.status})
                </option>
              ))}
            </select>
          </label>

          <div className="relative">
            <Search
              className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-muted"
              aria-hidden="true"
            />
            <input
              type="search"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Filter domain or company…"
              aria-label="Filter results by domain or company"
              className="rounded-[2px] border ls-hairline bg-ivory pl-8 pr-3 py-1.5 text-xs text-charcoal placeholder:text-muted focus:border-teal focus:outline-none"
            />
          </div>

          <select
            aria-label="Filter by status"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value as "all" | "completed" | "failed")}
            className="rounded-[2px] border ls-hairline bg-ivory px-2.5 py-1.5 font-mono text-xs text-charcoal"
          >
            <option value="all">All statuses</option>
            <option value="completed">Completed</option>
            <option value="failed">Failed</option>
          </select>
        </div>

        {resultsData && (
          <div className="flex items-center gap-3 font-mono text-xs text-muted">
            <StatusBadge status={resultsData.status} />
            <span className="ls-tabular">
              {resultsData.total_token_usage.total_tokens.toLocaleString()} tok ·{" "}
              {formatCostUsd(resultsData.total_token_usage.estimated_cost_usd)}
            </span>
          </div>
        )}
      </div>

      {errorMsg && (
        <div
          role="alert"
          className="rounded-[2px] border border-charcoal/25 bg-rose/40 px-4 py-3 text-xs text-charcoal"
        >
          {errorMsg}
          {!resultsData && (
            <div className="mt-3 flex gap-4 font-medium">
              <button type="button" className="underline" onClick={() => {
                setLoading(true);
                setErrorMsg(null);
                setReload((n) => n + 1);
              }}>Retry Load</button>
              <a className="underline" href="#/history">Return to History</a>
            </div>
          )}
        </div>
      )}

      {loading ? (
        <div className="rounded-[4px] border ls-hairline bg-[#FBF9F6] p-8 text-center text-sm text-muted">
          Loading research results…
        </div>
      ) : errorMsg && !resultsData ? null : !resultsData || filteredItems.length === 0 ? (
        <div className="rounded-[4px] border ls-hairline bg-[#FBF9F6] p-8 text-center">
          <p className="font-serif text-2xl text-forest">No matching company results</p>
          <p className="mt-1 text-sm text-muted">
            Run a new research batch in Workspace or adjust your active filters.
          </p>
        </div>
      ) : (
        <div className="overflow-x-auto rounded-[4px] border ls-hairline bg-[#FBF9F6]">
          <table className="w-full border-collapse text-left text-xs">
            <thead>
              <tr className="border-b ls-hairline bg-sand/75 font-mono text-[11px] uppercase tracking-wider text-charcoal">
                <th className="px-4 py-3">
                  <button
                    type="button"
                    onClick={() => toggleSort("domain")}
                    className="inline-flex items-center gap-1 hover:text-teal"
                  >
                    Company / Domain <ArrowUpDown className="h-3 w-3" aria-hidden="true" />
                  </button>
                </th>
                <th className="px-4 py-3">
                  <button
                    type="button"
                    onClick={() => toggleSort("status")}
                    className="inline-flex items-center gap-1 hover:text-teal"
                  >
                    Status <ArrowUpDown className="h-3 w-3" aria-hidden="true" />
                  </button>
                </th>
                <th className="px-4 py-3">
                  <button
                    type="button"
                    onClick={() => toggleSort("confidence")}
                    className="inline-flex items-center gap-1 hover:text-teal"
                  >
                    Confidence <ArrowUpDown className="h-3 w-3" aria-hidden="true" />
                  </button>
                </th>
                <th className="px-4 py-3">Emails</th>
                <th className="px-4 py-3">Leadership</th>
                <th className="px-4 py-3">
                  <button
                    type="button"
                    onClick={() => toggleSort("pages")}
                    className="inline-flex items-center gap-1 hover:text-teal"
                  >
                    Pages <ArrowUpDown className="h-3 w-3" aria-hidden="true" />
                  </button>
                </th>
                <th className="px-4 py-3">
                  <button
                    type="button"
                    onClick={() => toggleSort("tokens")}
                    className="inline-flex items-center gap-1 hover:text-teal"
                  >
                    Tokens / Cost <ArrowUpDown className="h-3 w-3" aria-hidden="true" />
                  </button>
                </th>
                <th className="px-4 py-3">
                  <button
                    type="button"
                    onClick={() => toggleSort("duration")}
                    className="inline-flex items-center gap-1 hover:text-teal"
                  >
                    Duration <ArrowUpDown className="h-3 w-3" aria-hidden="true" />
                  </button>
                </th>
                <th className="px-4 py-3 text-right">Dossier</th>
              </tr>
            </thead>
            <tbody className="divide-y ls-hairline">
              {filteredItems.map(({ result_id, result }) => {
                const intel = result.intelligence;
                const emailCount = intel?.contact_info?.emails.length ?? 0;
                const leaderCount = intel?.leadership.length ?? 0;
                const conf = intel?.confidence_score ?? 0;

                return (
                  <tr key={result_id} className="hover:bg-sand/30 transition-colors">
                    <td className="px-4 py-3">
                      <div className="font-medium text-charcoal">
                        {intel?.company_name || result.domain}
                      </div>
                      <div className="font-mono text-[11px] text-muted">{result.domain}</div>
                    </td>
                    <td className="px-4 py-3">
                      <StatusBadge status={result.status} />
                    </td>
                    <td className="px-4 py-3 font-mono ls-tabular">
                      {intel ? (
                        <div className="flex items-center gap-2">
                          <span className="w-9 text-charcoal">{formatConfidence(conf)}</span>
                          <div className="h-1.5 w-14 rounded-[1px] bg-sand overflow-hidden">
                            <div
                              className="h-full bg-forest"
                              style={{ width: `${Math.round(conf * 100)}%` }}
                            />
                          </div>
                        </div>
                      ) : (
                        <span className="text-muted">—</span>
                      )}
                    </td>
                    <td className="px-4 py-3 font-mono ls-tabular text-charcoal">
                      {emailCount}
                    </td>
                    <td className="px-4 py-3 font-mono ls-tabular text-charcoal">
                      {leaderCount}
                    </td>
                    <td className="px-4 py-3 font-mono ls-tabular text-muted">
                      {result.pages_visited}
                    </td>
                    <td className="px-4 py-3 font-mono ls-tabular">
                      <div className="text-charcoal">
                        {result.token_usage.total_tokens.toLocaleString()}
                      </div>
                      <div className="text-[11px] text-muted">
                        {formatCostUsd(result.token_usage.estimated_cost_usd)}
                      </div>
                    </td>
                    <td className="px-4 py-3 font-mono ls-tabular text-muted">
                      {formatDurationMs(result.duration_ms)}
                    </td>
                    <td className="px-4 py-3 text-right">
                      <button
                        type="button"
                        onClick={() => onOpenCompany(result_id)}
                        className="inline-flex items-center gap-1 rounded-[2px] border ls-hairline bg-ivory px-2.5 py-1 font-mono text-[11px] text-teal hover:bg-sand/70"
                      >
                        <span>Inspect</span>
                        <ExternalLink className="h-3 w-3" aria-hidden="true" />
                      </button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </motion.div>
  );
}
