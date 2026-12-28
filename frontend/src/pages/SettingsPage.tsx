import { useState } from "react";
import { motion } from "framer-motion";
import { Check, ShieldCheck } from "lucide-react";

import type { ConfigStatusResponse } from "../types/intelligence";
import {
  MAX_PAGES_PER_DOMAIN,
  MIN_PAGES_PER_DOMAIN,
  clampMaxPages,
  loadWorkspacePrefs,
  saveWorkspacePrefs,
} from "../utils/format";

interface SettingsPageProps {
  configStatus: ConfigStatusResponse | null;
  onRefreshStatus: () => void;
}

export function SettingsPage({ configStatus, onRefreshStatus }: SettingsPageProps) {
  const initial = loadWorkspacePrefs();
  const [defaultMaxPages, setDefaultMaxPages] = useState(initial.defaultMaxPages);
  const [defaultExternalSearch, setDefaultExternalSearch] = useState(
    initial.defaultExternalSearch,
  );
  const [savedNotice, setSavedNotice] = useState(false);

  const handleSavePrefs = () => {
    const clamped = clampMaxPages(defaultMaxPages);
    setDefaultMaxPages(clamped);
    saveWorkspacePrefs({ defaultMaxPages: clamped, defaultExternalSearch });
    setSavedNotice(true);
    window.setTimeout(() => setSavedNotice(false), 2000);
  };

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
            Runtime &amp; Preferences
          </span>
          <h1 className="font-serif text-3xl text-forest sm:text-4xl">
            System Configuration
          </h1>
        </div>
        <button
          type="button"
          onClick={onRefreshStatus}
          className="rounded-[2px] border ls-hairline bg-[#FBF9F6] px-3 py-1.5 font-mono text-xs text-charcoal hover:bg-sand/60"
        >
          Refresh Status
        </button>
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        {/* Server Runtime & Credential Readiness */}
        <section className="lg:col-span-7 rounded-[4px] border ls-hairline bg-[#FBF9F6] p-6 space-y-5">
          <div className="flex items-center justify-between border-b ls-hairline pb-3">
            <h2 className="font-serif text-2xl text-forest">Backend Readiness</h2>
            <span className="inline-flex items-center gap-1.5 font-mono text-[11px] text-forest">
              <ShieldCheck className="h-4 w-4" aria-hidden="true" />
              Keys remain server-side
            </span>
          </div>

          {!configStatus ? (
            <p className="text-sm text-muted">Unable to load runtime configuration.</p>
          ) : (
            <>
              <dl className="grid grid-cols-1 gap-3 sm:grid-cols-2 text-xs font-mono">
                <div className="rounded-[2px] border ls-hairline bg-ivory p-3">
                  <dt className="text-[10px] uppercase text-muted">LLM Provider &amp; Model</dt>
                  <dd className="mt-1 text-charcoal font-medium">
                    {configStatus.llm_provider} / {configStatus.llm_model}
                  </dd>
                </div>
                <div className="rounded-[2px] border ls-hairline bg-ivory p-3">
                  <dt className="text-[10px] uppercase text-muted">LLM Credentials</dt>
                  <dd className="mt-1 text-charcoal">
                    {configStatus.llm_configured ? "Configured" : "Missing"}
                  </dd>
                </div>
                <div className="rounded-[2px] border ls-hairline bg-ivory p-3">
                  <dt className="text-[10px] uppercase text-muted">Tavily External Search</dt>
                  <dd className="mt-1 text-charcoal">
                    {configStatus.tavily_configured ? "Configured" : "Disabled (no key)"}
                  </dd>
                </div>
                <div className="rounded-[2px] border ls-hairline bg-ivory p-3">
                  <dt className="text-[10px] uppercase text-muted">Database &amp; Browser</dt>
                  <dd className="mt-1 text-charcoal">
                    SQLite: {configStatus.database} · Chromium:{" "}
                    {configStatus.browser_available ? "Ready" : "Unavailable"}
                  </dd>
                </div>
              </dl>

              <div className="border-t ls-hairline pt-4">
                <h3 className="font-sans text-xs font-semibold uppercase tracking-wider text-muted mb-3">
                  Server Research Budgets &amp; Limits
                </h3>
                <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 font-mono text-xs">
                  {Object.entries(configStatus.limits).map(([k, v]) => (
                    <div
                      key={k}
                      className="flex items-center justify-between rounded-[2px] bg-ivory px-3 py-1.5 border ls-hairline"
                    >
                      <span className="text-muted">{k}</span>
                      <span className="text-charcoal">{String(v)}</span>
                    </div>
                  ))}
                </div>
              </div>
            </>
          )}
        </section>

        {/* Local Workspace Defaults */}
        <section className="lg:col-span-5 rounded-[4px] border ls-hairline bg-[#FBF9F6] p-6 space-y-4">
          <h2 className="font-serif text-2xl text-forest border-b ls-hairline pb-3">
            Workspace Defaults
          </h2>
          <p className="text-xs leading-relaxed text-muted">
            Configure default batch parameters for new research submissions in this browser.
          </p>

          <label className="block text-xs">
            <span className="font-medium text-charcoal">Default max pages per domain</span>
            <input
              type="number"
              min={MIN_PAGES_PER_DOMAIN}
              max={MAX_PAGES_PER_DOMAIN}
              value={defaultMaxPages}
              onChange={(e) => setDefaultMaxPages(Number(e.target.value))}
              onBlur={() => setDefaultMaxPages((v) => clampMaxPages(v))}
              className="mt-1.5 w-full rounded-[2px] border ls-hairline bg-ivory px-3 py-2 font-mono text-xs text-charcoal"
            />
          </label>

          <label className="flex items-center gap-2.5 text-xs text-charcoal cursor-pointer pt-1">
            <input
              type="checkbox"
              checked={defaultExternalSearch}
              onChange={(e) => setDefaultExternalSearch(e.target.checked)}
              className="h-3.5 w-3.5 accent-teal"
            />
            <span>Enable Tavily external LinkedIn enrichment by default</span>
          </label>

          <div className="pt-2 flex items-center gap-3">
            <button
              type="button"
              onClick={handleSavePrefs}
              className="rounded-[2px] bg-teal px-4 py-2 text-xs font-medium text-ivory hover:bg-forest"
            >
              Save Preferences
            </button>
            {savedNotice && (
              <span className="inline-flex items-center gap-1 font-mono text-xs text-forest">
                <Check className="h-3.5 w-3.5" aria-hidden="true" />
                Saved
              </span>
            )}
          </div>
        </section>
      </div>
    </motion.div>
  );
}
