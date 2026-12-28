import { useCallback, useEffect, useState } from "react";
import { motion } from "framer-motion";

import { ApiError, fetchAnalytics } from "../services/api";
import type { AnalyticsResponse } from "../types/intelligence";
import { formatCostUsd, formatDurationMs } from "../utils/format";

export function AnalyticsPage() {
  const [data, setData] = useState<AnalyticsResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");

  const loadAnalytics = useCallback(async () => {
    setLoading(true);
    setErrorMsg(null);
    try {
      const res = await fetchAnalytics(dateFrom || undefined, dateTo || undefined);
      setData(res);
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "Failed to load analytics.");
    } finally {
      setLoading(false);
    }
  }, [dateFrom, dateTo]);

  useEffect(() => {
    void loadAnalytics();
  }, [loadAnalytics]);

  const maxDailyCompanies = data
    ? Math.max(1, ...data.daily_activity.map((d) => d.companies))
    : 1;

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
            Database Telemetry
          </span>
          <h1 className="font-serif text-3xl text-forest sm:text-4xl">Research Analytics</h1>
        </div>

        <div className="flex flex-wrap items-center gap-2 text-xs">
          <label className="inline-flex items-center gap-1.5">
            <span className="font-mono text-[11px] text-muted">From</span>
            <input
              type="date"
              value={dateFrom}
              onChange={(e) => setDateFrom(e.target.value)}
              className="rounded-[2px] border ls-hairline bg-[#FBF9F6] px-2 py-1 font-mono text-xs text-charcoal"
            />
          </label>
          <label className="inline-flex items-center gap-1.5">
            <span className="font-mono text-[11px] text-muted">To</span>
            <input
              type="date"
              value={dateTo}
              onChange={(e) => setDateTo(e.target.value)}
              className="rounded-[2px] border ls-hairline bg-[#FBF9F6] px-2 py-1 font-mono text-xs text-charcoal"
            />
          </label>
          {(dateFrom || dateTo) && (
            <button
              type="button"
              onClick={() => {
                setDateFrom("");
                setDateTo("");
              }}
              className="rounded-[2px] border ls-hairline bg-sand/60 px-2.5 py-1 font-mono text-[11px] text-charcoal"
            >
              Clear
            </button>
          )}
        </div>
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
          Computing database analytics…
        </div>
      ) : !data || data.total_jobs === 0 ? (
        <div className="rounded-[4px] border ls-hairline bg-[#FBF9F6] p-8 text-center">
          <p className="font-serif text-2xl text-forest">No recorded analytics yet</p>
          <p className="mt-1 text-sm text-muted">
            Metrics populate strictly from persisted SQLite research runs.
          </p>
        </div>
      ) : (
        <>
          {/* Summary Grid */}
          <section className="grid grid-cols-2 gap-4 sm:grid-cols-4">
            {[
              { label: "Total Jobs", value: String(data.total_jobs), sub: `${data.retried_executions} retries` },
              {
                label: "Companies Researched",
                value: String(data.total_companies),
                sub: `${data.total_pages_crawled} pages crawled`,
              },
              {
                label: "Success Rate",
                value: `${Math.round(data.success_rate * 100)}%`,
                sub: `${data.successful_domains} ok · ${data.failed_domains} failed`,
              },
              {
                label: "Avg Confidence",
                value: `${Math.round(data.average_confidence * 100)}%`,
                sub: `Avg ${formatDurationMs(data.average_duration_ms)}`,
              },
              {
                label: "Total Tokens",
                value: data.total_tokens.toLocaleString(),
                sub: `${data.prompt_tokens.toLocaleString()} in · ${data.completion_tokens.toLocaleString()} out`,
              },
              {
                label: "LLM Requests",
                value: String(data.llm_requests),
                sub: `${data.search_requests} Tavily searches`,
              },
              {
                label: "Est. LLM Cost",
                value: formatCostUsd(data.estimated_llm_cost_usd),
                sub: data.currency,
              },
              {
                label: "Est. Search Cost",
                value: formatCostUsd(data.estimated_search_cost_usd),
                sub: data.search_requests > 0 ? "Unit cost unconfigured" : "Unused",
              },
            ].map((card) => (
              <div
                key={card.label}
                className="rounded-[4px] border ls-hairline bg-[#FBF9F6] p-4"
              >
                <span className="font-mono text-[10px] uppercase tracking-wider text-muted">
                  {card.label}
                </span>
                <div className="mt-1 font-serif text-2xl text-forest ls-tabular">
                  {card.value}
                </div>
                <div className="mt-1 font-mono text-[11px] text-muted">{card.sub}</div>
              </div>
            ))}
          </section>

          {/* Outcome Breakdown & Daily Activity */}
          <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
            <section className="lg:col-span-5 rounded-[4px] border ls-hairline bg-[#FBF9F6] p-5">
              <h2 className="font-serif text-xl text-forest border-b ls-hairline pb-2.5">
                Outcome Breakdown
              </h2>
              <div className="mt-4 space-y-3 text-xs font-mono">
                {[
                  { label: "Successful domains", count: data.successful_domains, bar: "bg-forest" },
                  { label: "Failed domains", count: data.failed_domains, bar: "bg-rose" },
                  { label: "Cancelled domains", count: data.cancelled_domains, bar: "bg-muted" },
                  {
                    label: "Partial enrichment",
                    count: data.partial_enrichment_domains,
                    bar: "bg-sage",
                  },
                  { label: "Interrupted jobs", count: data.interrupted_jobs, bar: "bg-teal" },
                ].map((row) => {
                  const pct =
                    data.total_companies > 0
                      ? Math.min(100, Math.round((row.count / data.total_companies) * 100))
                      : 0;
                  return (
                    <div key={row.label} className="space-y-1">
                      <div className="flex justify-between">
                        <span className="text-charcoal">{row.label}</span>
                        <span className="ls-tabular text-muted">{row.count}</span>
                      </div>
                      <div className="h-2 w-full rounded-[1px] bg-sand overflow-hidden">
                        <div className={`h-full ${row.bar}`} style={{ width: `${pct}%` }} />
                      </div>
                    </div>
                  );
                })}
              </div>
            </section>

            <section className="lg:col-span-7 rounded-[4px] border ls-hairline bg-[#FBF9F6] p-5">
              <h2 className="font-serif text-xl text-forest border-b ls-hairline pb-2.5">
                Daily Research Activity
              </h2>
              {data.daily_activity.length === 0 ? (
                <p className="mt-4 text-xs text-muted">No daily records in selected range.</p>
              ) : (
                <div className="mt-4 space-y-3">
                  {data.daily_activity.map((pt) => {
                    const widthPct = Math.round((pt.companies / maxDailyCompanies) * 100);
                    return (
                      <div key={pt.date} className="grid grid-cols-12 items-center gap-3 text-xs font-mono">
                        <span className="col-span-3 text-muted">{pt.date}</span>
                        <div className="col-span-6 h-3 rounded-[1px] bg-sand overflow-hidden">
                          <div
                            className="h-full bg-teal"
                            style={{ width: `${widthPct}%` }}
                          />
                        </div>
                        <span className="col-span-3 text-right ls-tabular text-charcoal">
                          {pt.jobs}j · {pt.companies}c
                        </span>
                      </div>
                    );
                  })}
                </div>
              )}

              {data.provider_model_usage.length > 0 && (
                <div className="mt-6 border-t ls-hairline pt-4">
                  <h3 className="font-sans text-xs font-semibold uppercase tracking-wider text-muted mb-2.5">
                    Provider &amp; Model Usage
                  </h3>
                  <div className="divide-y ls-hairline font-mono text-xs">
                    {data.provider_model_usage.map((pm, idx) => (
                      <div key={idx} className="flex items-center justify-between py-2">
                        <span className="text-charcoal">
                          {pm.provider || "unknown"} / {pm.model || "unknown"}
                        </span>
                        <span className="ls-tabular text-muted">
                          {pm.requests} req · {pm.total_tokens.toLocaleString()} tok
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </section>
          </div>
        </>
      )}
    </motion.div>
  );
}
