import { useEffect, useState } from "react";
import { motion } from "framer-motion";
import { ArrowLeft, ExternalLink, Mail, UserCheck } from "lucide-react";

import { ApiError, fetchCompanyDetail } from "../services/api";
import type { CompanyDetailResponse } from "../types/intelligence";
import {
  formatConfidence,
  formatCostUsd,
  formatDurationMs,
} from "../utils/format";
import { AvailabilityBadge, StatusBadge } from "../components/StatusBadge";

interface CompanyPageProps {
  resultId: number;
  onBackToResults: (jobId?: string) => void;
}

export function CompanyPage({ resultId, onBackToResults }: CompanyPageProps) {
  const [data, setData] = useState<CompanyDetailResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [showTrace, setShowTrace] = useState(false);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setErrorMsg(null);
    fetchCompanyDetail(resultId)
      .then((res) => {
        if (active) setData(res);
      })
      .catch((err) => {
        if (active) {
          setErrorMsg(err instanceof ApiError ? err.message : "Failed to load company dossier.");
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [resultId]);

  if (loading) {
    return (
      <div className="rounded-[4px] border ls-hairline bg-[#FBF9F6] p-8 text-center text-sm text-muted">
        Loading company intelligence dossier…
      </div>
    );
  }

  if (errorMsg || !data) {
    return (
      <div className="space-y-4">
        <button
          type="button"
          onClick={() => onBackToResults()}
          className="inline-flex items-center gap-1.5 font-mono text-xs text-teal hover:underline"
        >
          <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
          Back to Results
        </button>
        <div
          role="alert"
          className="rounded-[4px] border border-charcoal/25 bg-rose/40 p-6 text-sm text-charcoal"
        >
          {errorMsg || "Company dossier not found."}
        </div>
      </div>
    );
  }

  const intel = data.intelligence;

  return (
    <motion.div
      initial={{ opacity: 0, y: 6 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.18, ease: "easeOut" }}
      className="space-y-6"
    >
      <div className="flex flex-wrap items-center justify-between gap-3">
        <button
          type="button"
          onClick={() => onBackToResults(data.job_id)}
          className="inline-flex items-center gap-1.5 font-mono text-xs text-teal hover:underline"
        >
          <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
          Back to Job Results
        </button>
        <span className="font-mono text-[11px] text-muted">
          Result #{data.result_id} · Job {data.job_id.slice(0, 8)}
        </span>
      </div>

      {/* Dossier Header */}
      <header className="rounded-[4px] border ls-hairline bg-[#FBF9F6] p-6">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <div className="flex flex-wrap items-center gap-3">
              <h1 className="font-serif text-4xl text-forest">
                {data.company_name || data.domain}
              </h1>
              <StatusBadge status={data.status} />
            </div>
            <p className="mt-1 font-mono text-xs text-muted">{data.domain}</p>
          </div>

          <div className="flex items-center gap-4 rounded-[2px] border ls-hairline bg-ivory px-4 py-2.5">
            <div>
              <span className="block font-mono text-[10px] uppercase text-muted">
                Confidence
              </span>
              <span className="font-serif text-2xl text-forest ls-tabular">
                {formatConfidence(data.confidence_score)}
              </span>
            </div>
            <div className="h-8 w-px bg-charcoal/15" />
            <div>
              <span className="block font-mono text-[10px] uppercase text-muted">
                Extraction
              </span>
              <span className="font-mono text-xs uppercase text-charcoal">
                {data.extraction_status}
              </span>
            </div>
          </div>
        </div>

        {data.warnings.length > 0 && (
          <div className="mt-4 rounded-[2px] border border-charcoal/20 bg-rose/30 px-4 py-3 text-xs text-charcoal">
            <span className="font-mono text-[10px] uppercase tracking-wider font-semibold">
              Verification Notes:
            </span>
            <ul className="mt-1 list-disc pl-4 space-y-0.5">
              {data.warnings.map((w) => (
                <li key={w}>{w}</li>
              ))}
            </ul>
          </div>
        )}
      </header>

      {/* Main Dossier Grid */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        <div className="lg:col-span-8 space-y-6">
          {/* Overview & ICP */}
          <section className="rounded-[4px] border ls-hairline bg-[#FBF9F6] p-6 space-y-5">
            <div>
              <h2 className="font-serif text-2xl text-forest">Company Overview</h2>
              <p className="mt-2 text-sm leading-relaxed text-charcoal">
                {data.company_overview || "No verified two-sentence overview available."}
              </p>
            </div>

            <div className="border-t ls-hairline pt-4">
              <h3 className="font-sans text-xs font-semibold uppercase tracking-wider text-muted">
                Target Audience / Ideal Customer Profile
              </h3>
              <p className="mt-1.5 text-sm leading-relaxed text-charcoal">
                {data.target_audience_icp || "Target audience / ICP unavailable."}
              </p>
            </div>
          </section>

          {/* Leadership & Public Contacts */}
          <div className="grid grid-cols-1 gap-6 md:grid-cols-2">
            <section className="rounded-[4px] border ls-hairline bg-[#FBF9F6] p-5">
              <div className="flex items-center justify-between border-b ls-hairline pb-2.5">
                <h2 className="font-serif text-xl text-forest flex items-center gap-2">
                  <UserCheck className="h-4 w-4 text-teal" aria-hidden="true" />
                  Leadership
                </h2>
                <AvailabilityBadge
                  value={intel?.leadership_availability ?? "unavailable"}
                />
              </div>

              {data.leadership.length === 0 ? (
                <p className="mt-3 text-xs text-muted">
                  No verified target-company executives found on crawled pages.
                </p>
              ) : (
                <ul className="mt-3 divide-y ls-hairline">
                  {data.leadership.map((member) => (
                    <li key={member.name} className="py-2.5 flex items-start justify-between gap-2">
                      <div>
                        <div className="text-sm font-medium text-charcoal">{member.name}</div>
                        <div className="text-xs text-muted">
                          {member.role || "Role not stated on source"}
                        </div>
                      </div>
                      {member.linkedin_url ? (
                        <a
                          href={member.linkedin_url}
                          target="_blank"
                          rel="noreferrer"
                          className="inline-flex items-center gap-1 rounded-[2px] border ls-hairline bg-ivory px-2 py-0.5 font-mono text-[10px] text-teal hover:bg-sand/60"
                        >
                          LinkedIn
                          <ExternalLink className="h-2.5 w-2.5" aria-hidden="true" />
                        </a>
                      ) : (
                        <span className="font-mono text-[10px] text-muted">No profile</span>
                      )}
                    </li>
                  ))}
                </ul>
              )}
            </section>

            <section className="rounded-[4px] border ls-hairline bg-[#FBF9F6] p-5">
              <div className="flex items-center justify-between border-b ls-hairline pb-2.5">
                <h2 className="font-serif text-xl text-forest flex items-center gap-2">
                  <Mail className="h-4 w-4 text-teal" aria-hidden="true" />
                  Public Contact Emails
                </h2>
                <AvailabilityBadge
                  value={intel?.contact_info?.emails_availability ?? "unavailable"}
                />
              </div>

              {data.emails.length === 0 ? (
                <p className="mt-3 text-xs text-muted">
                  No public contact email addresses found.
                </p>
              ) : (
                <ul className="mt-3 space-y-2">
                  {data.emails.map((email) => (
                    <li
                      key={email}
                      className="rounded-[2px] border ls-hairline bg-ivory px-3 py-1.5 font-mono text-xs text-charcoal"
                    >
                      {email}
                    </li>
                  ))}
                </ul>
              )}
            </section>
          </div>

          {/* Source Citations */}
          <section className="rounded-[4px] border ls-hairline bg-[#FBF9F6] p-5">
            <h2 className="font-serif text-xl text-forest border-b ls-hairline pb-2.5">
              Supporting Source Evidence ({data.sources.length})
            </h2>
            {data.sources.length === 0 ? (
              <p className="mt-3 text-xs text-muted">No source citations recorded.</p>
            ) : (
              <div className="mt-3 divide-y ls-hairline">
                {data.sources.map((src, idx) => (
                  <div key={`${src.url}-${src.field_name}-${idx}`} className="py-2.5 text-xs">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <a
                        href={src.url}
                        target="_blank"
                        rel="noreferrer"
                        className="font-mono text-teal hover:underline break-all"
                      >
                        {src.url}
                      </a>
                      <div className="flex items-center gap-1.5 font-mono text-[10px] uppercase">
                        <span className="rounded-[2px] bg-sand px-1.5 py-0.5 text-charcoal">
                          {src.page_category}
                        </span>
                        <span className="rounded-[2px] bg-sage/20 px-1.5 py-0.5 text-forest">
                          {src.source_type}
                        </span>
                      </div>
                    </div>
                    {src.excerpt && (
                      <p className="mt-1 text-muted leading-relaxed">{src.excerpt}</p>
                    )}
                  </div>
                ))}
              </div>
            )}
          </section>
        </div>

        {/* Side Rail: Metrics, Confidence Explanation & Trace */}
        <aside className="lg:col-span-4 space-y-6">
          <section className="rounded-[4px] border ls-hairline bg-[#FBF9F6] p-5">
            <h2 className="font-serif text-xl text-forest border-b ls-hairline pb-2.5">
              Confidence Calibration
            </h2>
            <p className="mt-3 text-xs leading-relaxed text-muted">
              Score reflects verified field completeness, high-signal page coverage, leadership
              role &amp; LinkedIn verification, and deduplicated evidence URLs.
            </p>
            {data.confidence_breakdown ? (
              <div className="mt-4 space-y-2.5 text-xs font-mono">
                {Object.entries(data.confidence_breakdown).map(([key, val]) => (
                  <div key={key} className="flex items-center justify-between">
                    <span className="text-muted">{key}</span>
                    <span className="ls-tabular text-charcoal">{val}</span>
                  </div>
                ))}
              </div>
            ) : (
              <div className="mt-4 flex items-center justify-between font-mono text-xs">
                <span className="text-muted">Composite score</span>
                <span className="text-forest font-medium">
                  {formatConfidence(data.confidence_score)}
                </span>
              </div>
            )}
          </section>

          <section className="rounded-[4px] border ls-hairline bg-[#FBF9F6] p-5">
            <h2 className="font-serif text-xl text-forest border-b ls-hairline pb-2.5">
              Crawl &amp; Token Accounting
            </h2>
            <dl className="mt-3 space-y-2 text-xs font-mono">
              <div className="flex justify-between">
                <dt className="text-muted">Pages discovered</dt>
                <dd className="ls-tabular text-charcoal">{data.pages_discovered}</dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-muted">Pages visited</dt>
                <dd className="ls-tabular text-charcoal">{data.pages_visited}</dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-muted">Duration</dt>
                <dd className="ls-tabular text-charcoal">{formatDurationMs(data.duration_ms)}</dd>
              </div>
              <div className="flex justify-between border-t ls-hairline pt-2">
                <dt className="text-muted">Prompt tokens</dt>
                <dd className="ls-tabular text-charcoal">
                  {data.token_usage.prompt_tokens.toLocaleString()}
                </dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-muted">Completion tokens</dt>
                <dd className="ls-tabular text-charcoal">
                  {data.token_usage.completion_tokens.toLocaleString()}
                </dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-muted">LLM / Search calls</dt>
                <dd className="ls-tabular text-charcoal">
                  {data.token_usage.llm_requests} / {data.token_usage.search_requests}
                </dd>
              </div>
              <div className="flex justify-between border-t ls-hairline pt-2">
                <dt className="text-muted">Est. LLM cost</dt>
                <dd className="ls-tabular text-forest font-medium">
                  {formatCostUsd(data.token_usage.estimated_cost_usd)}
                </dd>
              </div>
            </dl>
          </section>

          <section className="rounded-[4px] border ls-hairline bg-[#FBF9F6] p-5">
            <div className="flex items-center justify-between">
              <h2 className="font-serif text-xl text-forest">
                Agent Trace ({data.execution_trace.length})
              </h2>
              <button
                type="button"
                onClick={() => setShowTrace((p) => !p)}
                className="font-mono text-[11px] text-teal hover:underline"
              >
                {showTrace ? "Collapse" : "Expand"}
              </button>
            </div>
            {showTrace && (
              <ol className="mt-3 space-y-2 border-t ls-hairline pt-3 font-mono text-[11px]">
                {data.execution_trace.map((step, idx) => (
                  <li key={idx} className="rounded-[2px] bg-ivory p-2 border ls-hairline">
                    <div className="flex justify-between text-forest">
                      <span>
                        #{String(step.step ?? idx + 1)} {String(step.node ?? "")}
                      </span>
                      <span>{String(step.duration_ms ?? 0)}ms</span>
                    </div>
                    <div className="mt-0.5 text-muted">{String(step.outcome ?? "")}</div>
                  </li>
                ))}
              </ol>
            )}
          </section>
        </aside>
      </div>
    </motion.div>
  );
}
