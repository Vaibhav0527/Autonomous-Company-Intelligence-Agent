import { useCallback, useEffect, useState } from "react";
import { motion } from "framer-motion";
import { ChevronLeft, ChevronRight, Download, Search } from "lucide-react";

import {
  ApiError,
  fetchHistory,
  getExportCsvUrl,
  getExportJsonUrl,
} from "../services/api";
import type { HistoryListResponse } from "../types/intelligence";
import { formatCostUsd, formatTimestamp } from "../utils/format";
import { StatusBadge } from "../components/StatusBadge";

interface HistoryPageProps {
  onOpenWorkspace: (jobId: string) => void;
  onOpenResults: (jobId: string) => void;
}

export function HistoryPage({ onOpenWorkspace, onOpenResults }: HistoryPageProps) {
  const [data, setData] = useState<HistoryListResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const [page, setPage] = useState(1);
  const [domainFilter, setDomainFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [sortOrder, setSortOrder] = useState<"desc" | "asc">("desc");
  const pageSize = 10;

  const loadHistory = useCallback(async () => {
    setLoading(true);
    setErrorMsg(null);
    try {
      const res = await fetchHistory({
        page,
        page_size: pageSize,
        domain: domainFilter.trim() || undefined,
        status: statusFilter || undefined,
        sort_by: "created_at",
        sort_order: sortOrder,
      });
      setData(res);
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "Failed to load research history.");
    } finally {
      setLoading(false);
    }
  }, [page, domainFilter, statusFilter, sortOrder]);

  useEffect(() => {
    void loadHistory();
  }, [loadHistory]);

  const totalPages = data ? Math.max(1, Math.ceil(data.total / pageSize)) : 1;

  return (
    <motion.div
      initial={{ opacity: 0, y: 6 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.18, ease: "easeOut" }}
      className="space-y-5"
    >
      <div className="border-b ls-hairline pb-4">
        <span className="font-mono text-[11px] uppercase tracking-[0.16em] text-muted">
          Persisted Archive
        </span>
        <h1 className="font-serif text-3xl text-forest sm:text-4xl">Research History</h1>
      </div>

      {/* Filters */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-[4px] border ls-hairline bg-[#FBF9F6] p-3">
        <div className="flex flex-wrap items-center gap-3">
          <div className="relative">
            <Search
              className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-muted"
              aria-hidden="true"
            />
            <input
              type="search"
              value={domainFilter}
              onChange={(e) => {
                setPage(1);
                setDomainFilter(e.target.value);
              }}
              placeholder="Search domain…"
              aria-label="Search history by domain"
              className="rounded-[2px] border ls-hairline bg-ivory pl-8 pr-3 py-1.5 text-xs text-charcoal placeholder:text-muted focus:border-teal focus:outline-none"
            />
          </div>

          <select
            aria-label="Filter history by status"
            value={statusFilter}
            onChange={(e) => {
              setPage(1);
              setStatusFilter(e.target.value);
            }}
            className="rounded-[2px] border ls-hairline bg-ivory px-2.5 py-1.5 font-mono text-xs text-charcoal"
          >
            <option value="">All statuses</option>
            <option value="completed">Completed</option>
            <option value="partial_failure">Partial Failure</option>
            <option value="failed">Failed</option>
            <option value="cancelled">Cancelled</option>
            <option value="interrupted">Interrupted</option>
            <option value="running">Running</option>
          </select>

          <select
            aria-label="Sort order"
            value={sortOrder}
            onChange={(e) => setSortOrder(e.target.value as "desc" | "asc")}
            className="rounded-[2px] border ls-hairline bg-ivory px-2.5 py-1.5 font-mono text-xs text-charcoal"
          >
            <option value="desc">Newest first</option>
            <option value="asc">Oldest first</option>
          </select>
        </div>

        <span className="font-mono text-xs text-muted">
          {data ? `${data.total} total run(s)` : "—"}
        </span>
      </div>

      {errorMsg && (
        <div
          role="alert"
          className="rounded-[2px] border border-charcoal/25 bg-rose/40 px-4 py-3 text-xs text-charcoal"
        >
          {errorMsg}
        </div>
      )}

      {loading ? (
        <div className="rounded-[4px] border ls-hairline bg-[#FBF9F6] p-8 text-center text-sm text-muted">
          Loading persisted research runs…
        </div>
      ) : !data || data.items.length === 0 ? (
        <div className="rounded-[4px] border ls-hairline bg-[#FBF9F6] p-8 text-center">
          <p className="font-serif text-2xl text-forest">No recorded research runs</p>
          <p className="mt-1 text-sm text-muted">
            Completed and active research jobs are saved here automatically.
          </p>
        </div>
      ) : (
        <div className="overflow-x-auto rounded-[4px] border ls-hairline bg-[#FBF9F6]">
          <table className="w-full border-collapse text-left text-xs">
            <thead>
              <tr className="border-b ls-hairline bg-sand/75 font-mono text-[11px] uppercase tracking-wider text-charcoal">
                <th className="px-4 py-3">Timestamp</th>
                <th className="px-4 py-3">Domains</th>
                <th className="px-4 py-3">Status</th>
                <th className="px-4 py-3">Progress</th>
                <th className="px-4 py-3">Tokens / Cost</th>
                <th className="px-4 py-3 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y ls-hairline">
              {data.items.map((job) => (
                <tr key={job.job_id} className="hover:bg-sand/30 transition-colors">
                  <td className="px-4 py-3 font-mono text-[11px] text-muted whitespace-nowrap">
                    <div>{formatTimestamp(job.created_at)}</div>
                    <div className="text-[10px]">{job.job_id.slice(0, 8)}</div>
                  </td>
                  <td className="px-4 py-3">
                    <div className="flex flex-wrap gap-1">
                      {job.domains.map((d) => (
                        <span
                          key={d}
                          className="rounded-[2px] border ls-hairline bg-ivory px-1.5 py-0.5 font-mono text-[11px] text-charcoal"
                        >
                          {d}
                        </span>
                      ))}
                    </div>
                  </td>
                  <td className="px-4 py-3">
                    <StatusBadge status={job.status} />
                  </td>
                  <td className="px-4 py-3 font-mono ls-tabular text-charcoal">
                    {job.completed_domains}/{job.total_domains}
                    {job.retry_count > 0 && (
                      <span className="ml-1.5 text-[10px] text-muted">
                        (retry {job.retry_count})
                      </span>
                    )}
                  </td>
                  <td className="px-4 py-3 font-mono ls-tabular">
                    <div className="text-charcoal">
                      {job.total_token_usage.total_tokens.toLocaleString()}
                    </div>
                    <div className="text-[11px] text-muted">
                      {formatCostUsd(job.total_token_usage.estimated_cost_usd)}
                    </div>
                  </td>
                  <td className="px-4 py-3 text-right whitespace-nowrap">
                    <div className="inline-flex items-center gap-1.5">
                      <button
                        type="button"
                        onClick={() => onOpenWorkspace(job.job_id)}
                        className="rounded-[2px] border ls-hairline bg-ivory px-2 py-1 font-mono text-[11px] text-charcoal hover:bg-sand/60"
                      >
                        Workspace
                      </button>
                      <button
                        type="button"
                        onClick={() => onOpenResults(job.job_id)}
                        className="rounded-[2px] bg-teal px-2 py-1 font-mono text-[11px] text-ivory hover:bg-forest"
                      >
                        Results
                      </button>
                      <a
                        href={getExportJsonUrl(job.job_id)}
                        download
                        title="Download JSON"
                        aria-label={`Download JSON for job ${job.job_id}`}
                        className="inline-flex items-center rounded-[2px] border ls-hairline bg-ivory p-1 text-charcoal hover:bg-sand/60"
                      >
                        <Download className="h-3.5 w-3.5" aria-hidden="true" />
                      </a>
                      <a
                        href={getExportCsvUrl(job.job_id)}
                        download
                        title="Download CSV"
                        aria-label={`Download CSV for job ${job.job_id}`}
                        className="inline-flex items-center rounded-[2px] border ls-hairline bg-ivory px-1.5 py-0.5 font-mono text-[10px] text-charcoal hover:bg-sand/60"
                      >
                        CSV
                      </a>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {data && data.total > pageSize && (
        <div className="flex items-center justify-between text-xs text-muted">
          <span className="font-mono">
            Page {page} of {totalPages}
          </span>
          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={page <= 1}
              onClick={() => setPage((p) => Math.max(1, p - 1))}
              className="inline-flex items-center gap-1 rounded-[2px] border ls-hairline bg-[#FBF9F6] px-2.5 py-1 disabled:opacity-40"
            >
              <ChevronLeft className="h-3.5 w-3.5" aria-hidden="true" />
              Prev
            </button>
            <button
              type="button"
              disabled={page >= totalPages}
              onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
              className="inline-flex items-center gap-1 rounded-[2px] border ls-hairline bg-[#FBF9F6] px-2.5 py-1 disabled:opacity-40"
            >
              Next
              <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
            </button>
          </div>
        </div>
      )}
    </motion.div>
  );
}
