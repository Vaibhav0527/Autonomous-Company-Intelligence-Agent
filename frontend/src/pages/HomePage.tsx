import { useEffect, useState, type FormEvent } from "react";
import { motion } from "framer-motion";
import { ArrowRight, Check, Database, Globe, Layers, Search } from "lucide-react";

import { ApiError, createResearchJob, fetchHistory } from "../services/api";
import type { ConfigStatusResponse, JobSummary } from "../types/intelligence";
import {
  MAX_PAGES_PER_DOMAIN,
  MIN_PAGES_PER_DOMAIN,
  SAMPLE_DOMAINS,
  clampMaxPages,
  formatTimestamp,
  loadWorkspacePrefs,
  parseDomainsInput,
} from "../utils/format";
import { StatusBadge } from "../components/StatusBadge";

interface HomePageProps {
  configStatus: ConfigStatusResponse | null;
  onJobCreated: (jobId: string) => void;
  onNavigate: (path: string) => void;
}

export function HomePage({ configStatus, onJobCreated, onNavigate }: HomePageProps) {
  const prefs = loadWorkspacePrefs();
  const [rawInput, setRawInput] = useState("");
  const [maxPages, setMaxPages] = useState(prefs.defaultMaxPages);
  const [enableSearch, setEnableSearch] = useState(prefs.defaultExternalSearch);
  const [submitting, setSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [recentJobs, setRecentJobs] = useState<JobSummary[]>([]);

  useEffect(() => {
    let active = true;
    fetchHistory({ page: 1, page_size: 3 })
      .then((res) => {
        if (active) setRecentJobs(res.items);
      })
      .catch(() => {
        // Offline banner is handled by AppShell.
      });
    return () => {
      active = false;
    };
  }, []);

  const parsed = parseDomainsInput(rawInput);

  const handleLoadSamples = () => {
    setRawInput(SAMPLE_DOMAINS.join("\n"));
    setErrorMsg(null);
  };

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setErrorMsg(null);
    if (parsed.valid.length === 0) {
      setErrorMsg("Enter at least one valid public domain (e.g. postman.com).");
      return;
    }
    setSubmitting(true);
    try {
      const safeMaxPages = clampMaxPages(maxPages);
      setMaxPages(safeMaxPages);
      const created = await createResearchJob({
        domains: parsed.valid,
        max_pages_per_domain: safeMaxPages,
        enable_external_search: enableSearch,
      });
      onJobCreated(created.job_id);
    } catch (err) {
      if (err instanceof ApiError) {
        setErrorMsg(err.message);
      } else {
        setErrorMsg("Unable to reach the LeadScope backend.");
      }
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <motion.div
      initial={{ opacity: 0, y: 6 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.2, ease: "easeOut" }}
      className="space-y-8"
    >
      {/* Asymmetric Editorial Hero */}
      <section className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        <div className="lg:col-span-7 rounded-[4px] border border-forest/25 bg-sage/25 p-6 sm:p-8">
          <div className="mb-4 flex items-center justify-between gap-2 border-b border-forest/15 pb-3">
            <span className="font-mono text-[11px] uppercase tracking-[0.16em] text-forest">
              Autonomous Intelligence Dossier
            </span>
            <span className="font-mono text-[11px] text-forest/80">
              Playwright · LangGraph · Gemini
            </span>
          </div>

          <h1 className="font-serif text-4xl leading-[1.08] text-forest sm:text-5xl">
            Structured company intelligence, grounded in primary sources.
          </h1>

          <p className="mt-4 max-w-xl text-sm leading-relaxed text-charcoal/85 sm:text-base">
            LeadScope renders live websites, discovers high-signal company and leadership pages,
            strips boilerplate, and extracts verified profiles with explicit citations and
            transparent cost accounting.
          </p>

          <form onSubmit={handleSubmit} className="mt-6 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <label
                htmlFor="home-domains-input"
                className="text-xs font-medium uppercase tracking-wider text-forest"
              >
                Target Company Domains
              </label>
              <button
                type="button"
                onClick={handleLoadSamples}
                className="rounded-[2px] border border-forest/30 bg-ivory/80 px-2.5 py-1 font-mono text-[11px] text-forest transition-colors hover:bg-ivory"
              >
                Load sample domains
              </button>
            </div>

            <textarea
              id="home-domains-input"
              rows={3}
              value={rawInput}
              onChange={(e) => setRawInput(e.target.value)}
              placeholder={"postman.com\nsupabase.com\nvapi.ai"}
              className="w-full rounded-[2px] border border-forest/30 bg-[#FBF9F6] p-3 font-mono text-sm text-charcoal placeholder:text-muted/70 focus:border-teal focus:outline-none"
            />

            {(parsed.valid.length > 0 || parsed.invalid.length > 0) && (
              <div className="flex flex-wrap items-center gap-2 text-xs">
                {parsed.valid.map((d) => (
                  <span
                    key={d}
                    className="inline-flex items-center gap-1 rounded-[2px] border border-forest/25 bg-ivory px-2 py-0.5 font-mono text-[11px] text-forest"
                  >
                    <Check className="h-3 w-3" aria-hidden="true" />
                    {d}
                  </span>
                ))}
                {parsed.invalid.map((d) => (
                  <span
                    key={d}
                    className="inline-flex items-center rounded-[2px] border border-charcoal/25 bg-rose/45 px-2 py-0.5 font-mono text-[11px] text-charcoal"
                  >
                    Invalid: {d}
                  </span>
                ))}
              </div>
            )}

            <div className="flex flex-wrap items-center justify-between gap-4 pt-1">
              <div className="flex flex-wrap items-center gap-4 text-xs text-charcoal">
                <label className="inline-flex items-center gap-2">
                  <span className="font-mono text-xs text-forest">Max pages</span>
                  <input
                    type="number"
                    aria-label="Maximum pages per domain"
                    min={MIN_PAGES_PER_DOMAIN}
                    max={MAX_PAGES_PER_DOMAIN}
                    value={maxPages}
                    onChange={(e) => setMaxPages(Number(e.target.value))}
                    onBlur={() => setMaxPages((v) => clampMaxPages(v))}
                    className="w-16 rounded-[2px] border border-forest/30 bg-[#FBF9F6] px-2 py-1 font-mono text-xs text-charcoal ls-tabular"
                  />
                </label>

                <label className="inline-flex items-center gap-2 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={enableSearch}
                    onChange={(e) => setEnableSearch(e.target.checked)}
                    className="h-3.5 w-3.5 accent-teal"
                  />
                  <span>Tavily LinkedIn enrichment</span>
                </label>
              </div>

              <button
                type="submit"
                disabled={submitting}
                className="inline-flex items-center gap-2 rounded-[2px] bg-teal px-4 py-2 text-sm font-medium text-ivory transition-colors hover:bg-forest disabled:opacity-60"
              >
                <span>{submitting ? "Queueing…" : "Launch Research"}</span>
                <ArrowRight className="h-4 w-4" aria-hidden="true" />
              </button>
            </div>

            {errorMsg && (
              <p
                role="alert"
                className="rounded-[2px] border border-charcoal/30 bg-rose/45 px-3 py-2 text-xs text-charcoal"
              >
                {errorMsg}
              </p>
            )}
          </form>
        </div>

        {/* Right Column: Original Editorial Dossier Architecture Panel */}
        <aside className="lg:col-span-5 flex flex-col justify-between rounded-[4px] border ls-hairline bg-[#FBF9F6] p-6">
          <div>
            <div className="flex items-center justify-between border-b ls-hairline pb-3">
              <span className="font-mono text-xs uppercase tracking-[0.14em] text-charcoal/80">
                Pipeline Architecture
              </span>
              <span className="rounded-[2px] bg-rose/45 px-2 py-0.5 font-mono text-[11px] uppercase tracking-wider text-charcoal">
                Evidence-First
              </span>
            </div>

            {/* Bespoke SVG Visualization: Domain Discovery -> Content Cleaning -> Structured Dossier */}
            <div className="mt-4 rounded-[2px] border ls-hairline bg-ivory p-3">
              <svg
                viewBox="0 0 420 112"
                className="w-full h-auto"
                role="img"
                aria-label="LeadScope pipeline diagram: Domain Discovery, Evidence Extraction, and Structured Company Intelligence"
              >
                <rect x="4" y="14" width="118" height="84" rx="2" fill="#81998E" fillOpacity="0.22" stroke="#304D45" strokeWidth="1.2" />
                <text x="14" y="34" fill="#304D45" fontSize="9.5" fontFamily="IBM Plex Mono, monospace">01 DISCOVERY</text>
                <text x="14" y="54" fill="#24332F" fontSize="11" fontFamily="DM Sans, sans-serif" fontWeight="600">Playwright</text>
                <text x="14" y="70" fill="#24332F" fontSize="10" fontFamily="DM Sans, sans-serif">JS Render &amp; Links</text>
                <line x1="14" y1="82" x2="108" y2="82" stroke="#304D45" strokeOpacity="0.3" strokeWidth="1" />

                <path d="M124 56 L146 56" stroke="#203E45" strokeWidth="1.5" />
                <polygon points="145,52 152,56 145,60" fill="#203E45" />

                <rect x="152" y="14" width="118" height="84" rx="2" fill="#E7DDD1" fillOpacity="0.8" stroke="#24332F" strokeOpacity="0.35" strokeWidth="1.2" />
                <text x="162" y="34" fill="#203E45" fontSize="9.5" fontFamily="IBM Plex Mono, monospace">02 EXTRACTION</text>
                <text x="162" y="54" fill="#24332F" fontSize="11" fontFamily="DM Sans, sans-serif" fontWeight="600">Clean &amp; Ground</text>
                <text x="162" y="70" fill="#24332F" fontSize="10" fontFamily="DM Sans, sans-serif">Emails &amp; Leaders</text>
                <line x1="162" y1="82" x2="256" y2="82" stroke="#24332F" strokeOpacity="0.25" strokeWidth="1" />

                <path d="M272 56 L294 56" stroke="#203E45" strokeWidth="1.5" />
                <polygon points="293,52 300,56 293,60" fill="#203E45" />

                <rect x="300" y="14" width="116" height="84" rx="2" fill="#D2B6B3" fillOpacity="0.45" stroke="#203E45" strokeWidth="1.2" />
                <text x="310" y="34" fill="#203E45" fontSize="9.5" fontFamily="IBM Plex Mono, monospace">03 DOSSIER</text>
                <text x="310" y="54" fill="#24332F" fontSize="11" fontFamily="DM Sans, sans-serif" fontWeight="600">Company Intel</text>
                <text x="310" y="70" fill="#24332F" fontSize="10" fontFamily="DM Sans, sans-serif">Cited &amp; Scored</text>
                <line x1="310" y1="82" x2="404" y2="82" stroke="#203E45" strokeOpacity="0.3" strokeWidth="1" />
              </svg>
            </div>

            <div className="mt-4 space-y-2.5">
              {[
                {
                  step: "01",
                  icon: Globe,
                  title: "Dynamic Browser Discovery",
                  detail: "Headless Chromium renders SPAs, respects robots.txt, and prioritizes About, Team & Contact routes.",
                  accent: "bg-sage/25 border-forest/20",
                },
                {
                  step: "02",
                  icon: Layers,
                  title: "Boilerplate Cleaning & Budgeting",
                  detail: "Trafilatura + DOM filters strip hidden traps while preserving visible emails and leadership context.",
                  accent: "bg-sand/60 border-charcoal/15",
                },
                {
                  step: "03",
                  icon: Database,
                  title: "Grounded Pydantic Extraction",
                  detail: "Strict two-sentence overviews, ICP, and leadership verified against source URLs before persistence.",
                  accent: "bg-rose/30 border-charcoal/15",
                },
                {
                  step: "04",
                  icon: Search,
                  title: "Adaptive Search & Audit Trail",
                  detail: "LangGraph routes missing LinkedIn profiles through Tavily with owner-identity verification.",
                  accent: "bg-teal/10 border-teal/25",
                },
              ].map((item) => {
                const Icon = item.icon;
                return (
                  <div
                    key={item.step}
                    className={`flex items-start gap-3 rounded-[2px] border p-2.5 ${item.accent}`}
                  >
                    <span className="font-mono text-xs font-medium text-forest pt-0.5">
                      {item.step}
                    </span>
                    <Icon className="h-4 w-4 shrink-0 text-teal mt-0.5" aria-hidden="true" />
                    <div className="min-w-0">
                      <h2 className="font-sans text-xs font-semibold uppercase tracking-wider text-charcoal">
                        {item.title}
                      </h2>
                      <p className="mt-0.5 text-[13px] leading-snug text-charcoal/80">
                        {item.detail}
                      </p>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>

          <div className="mt-5 border-t ls-hairline pt-4 flex items-center justify-between text-xs">
            <span className="text-muted">
              Browser:{" "}
              <span className="font-mono text-charcoal">
                {configStatus?.browser_available ? "Chromium Ready" : "Checking…"}
              </span>
            </span>
            <button
              type="button"
              onClick={() => onNavigate("#/settings")}
              className="font-mono text-[11px] text-teal underline underline-offset-4 hover:text-forest"
            >
              System status
            </button>
          </div>
        </aside>
      </section>

      {/* Recent Persisted Runs (only shown when real history exists) */}
      {recentJobs.length > 0 && (
        <section className="rounded-[4px] border ls-hairline bg-[#FBF9F6] p-5">
          <div className="mb-3 flex items-center justify-between border-b ls-hairline pb-2.5">
            <h2 className="font-serif text-xl text-forest">Recent Research Runs</h2>
            <button
              type="button"
              onClick={() => onNavigate("#/history")}
              className="font-mono text-xs text-teal hover:underline"
            >
              View all history
            </button>
          </div>
          <div className="divide-y ls-hairline">
            {recentJobs.map((job) => (
              <div
                key={job.job_id}
                className="flex flex-wrap items-center justify-between gap-3 py-2.5 text-sm"
              >
                <div className="flex flex-wrap items-center gap-2.5 min-w-0">
                  <StatusBadge status={job.status} />
                  <span className="font-mono text-xs text-charcoal truncate">
                    {job.domains.join(", ")}
                  </span>
                </div>
                <div className="flex items-center gap-4 text-xs text-muted">
                  <span className="font-mono ls-tabular">
                    {job.completed_domains}/{job.total_domains} domains
                  </span>
                  <span className="hidden sm:inline font-mono">
                    {formatTimestamp(job.created_at)}
                  </span>
                  <button
                    type="button"
                    onClick={() => onNavigate(`#/results/${job.job_id}`)}
                    className="rounded-[2px] border ls-hairline bg-ivory px-2.5 py-1 font-mono text-[11px] text-teal hover:bg-sand/60"
                  >
                    Results
                  </button>
                </div>
              </div>
            ))}
          </div>
        </section>
      )}
    </motion.div>
  );
}
