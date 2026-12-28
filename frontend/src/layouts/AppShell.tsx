import { useState, type ReactNode } from "react";
import { Menu, X } from "lucide-react";

import type { ConfigStatusResponse } from "../types/intelligence";
import { BrandMark } from "../components/BrandMark";

export type NavSection =
  | "home"
  | "workspace"
  | "results"
  | "company"
  | "history"
  | "analytics"
  | "settings";

interface AppShellProps {
  activeSection: NavSection;
  onNavigate: (path: string) => void;
  configStatus: ConfigStatusResponse | null;
  backendOffline: boolean;
  children: ReactNode;
}

const NAV_ITEMS: Array<{ id: NavSection; label: string; path: string }> = [
  { id: "home", label: "Overview", path: "#/" },
  { id: "workspace", label: "Workspace", path: "#/workspace" },
  { id: "results", label: "Results", path: "#/results" },
  { id: "history", label: "History", path: "#/history" },
  { id: "analytics", label: "Analytics", path: "#/analytics" },
  { id: "settings", label: "Settings", path: "#/settings" },
];

export function AppShell({
  activeSection,
  onNavigate,
  configStatus,
  backendOffline,
  children,
}: AppShellProps) {
  const [mobileOpen, setMobileOpen] = useState(false);

  const handleLink = (path: string) => {
    setMobileOpen(false);
    onNavigate(path);
  };

  return (
    <div className="min-h-screen flex flex-col bg-ivory text-charcoal ls-paper-grid">
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:absolute focus:left-4 focus:top-4 focus:z-50 focus:rounded-[2px] focus:bg-teal focus:px-3 focus:py-2 focus:text-sm focus:text-ivory"
      >
        Skip to main content
      </a>

      <header className="sticky top-0 z-30 border-b ls-hairline bg-ivory/95">
        <div className="mx-auto flex max-w-[1320px] items-center justify-between gap-4 px-4 py-3 sm:px-6 lg:px-8">
          <button
            type="button"
            onClick={() => handleLink("#/")}
            className="text-left focus-visible:outline-teal"
            aria-label="LeadScope Home"
          >
            <BrandMark />
          </button>

          <nav aria-label="Primary" className="hidden md:flex items-center gap-1">
            {NAV_ITEMS.map((item) => {
              const isActive =
                activeSection === item.id ||
                (activeSection === "company" && item.id === "results");
              return (
                <a
                  key={item.id}
                  href={item.path}
                  onClick={(e) => {
                    e.preventDefault();
                    handleLink(item.path);
                  }}
                  aria-current={isActive ? "page" : undefined}
                  className={`rounded-[2px] px-3 py-1.5 text-sm transition-colors ${
                    isActive
                      ? "bg-forest text-ivory font-medium"
                      : "text-charcoal/80 hover:bg-sand/70 hover:text-charcoal"
                  }`}
                >
                  {item.label}
                </a>
              );
            })}
          </nav>

          <div className="flex items-center gap-3">
            <div className="hidden sm:flex items-center gap-2 rounded-[2px] border ls-hairline bg-[#FBF9F6] px-2.5 py-1">
              <span
                className={`h-2 w-2 rounded-full ${
                  backendOffline
                    ? "bg-rose"
                    : configStatus?.llm_configured
                      ? "bg-forest"
                      : "bg-sage"
                }`}
                aria-hidden="true"
              />
              <span className="font-mono text-[11px] text-muted">
                {backendOffline
                  ? "API Offline"
                  : configStatus
                    ? `${configStatus.llm_provider} · ${configStatus.llm_model}`
                    : "Connecting…"}
              </span>
            </div>

            <button
              type="button"
              onClick={() => setMobileOpen((prev) => !prev)}
              className="md:hidden inline-flex items-center justify-center rounded-[2px] border ls-hairline bg-[#FBF9F6] p-2 text-charcoal hover:bg-sand/70"
              aria-expanded={mobileOpen}
              aria-label={mobileOpen ? "Close navigation menu" : "Open navigation menu"}
            >
              {mobileOpen ? <X className="h-4 w-4" /> : <Menu className="h-4 w-4" />}
            </button>
          </div>
        </div>

        {mobileOpen && (
          <nav
            aria-label="Mobile navigation"
            className="md:hidden border-t ls-hairline bg-[#FBF9F6] px-4 py-3"
          >
            <div className="flex flex-col gap-1">
              {NAV_ITEMS.map((item) => {
                const isActive = activeSection === item.id;
                return (
                  <a
                    key={item.id}
                    href={item.path}
                    onClick={(e) => {
                      e.preventDefault();
                      handleLink(item.path);
                    }}
                    aria-current={isActive ? "page" : undefined}
                    className={`rounded-[2px] px-3 py-2 text-sm ${
                      isActive
                        ? "bg-forest text-ivory font-medium"
                        : "text-charcoal hover:bg-sand/60"
                    }`}
                  >
                    {item.label}
                  </a>
                );
              })}
            </div>
          </nav>
        )}
      </header>

      {backendOffline && (
        <div
          role="alert"
          className="border-b border-charcoal/20 bg-rose/40 px-4 py-2 text-center text-xs text-charcoal"
        >
          Backend API is unreachable at <span className="font-mono">/api</span>. Start FastAPI on{" "}
          <span className="font-mono">127.0.0.1:8000</span> to run live research or view stored records.
        </div>
      )}

      {!backendOffline && configStatus && !configStatus.llm_configured && (
        <div
          role="status"
          className="border-b border-charcoal/15 bg-sand/70 px-4 py-2 text-center text-xs text-charcoal"
        >
          LLM credentials for <span className="font-mono">{configStatus.llm_provider}</span> are not
          configured. Add your key in <span className="font-mono">.env</span> before launching new jobs.
        </div>
      )}

      <main id="main-content" className="flex-1 mx-auto w-full max-w-[1320px] px-4 py-6 sm:px-6 lg:px-8">
        {children}
      </main>

      <footer className="border-t ls-hairline bg-[#FBF9F6] py-4">
        <div className="mx-auto flex max-w-[1320px] flex-wrap items-center justify-between gap-2 px-4 text-xs text-muted sm:px-6 lg:px-8">
          <span>LeadScope · Autonomous Company Intelligence Agent</span>
          <span className="font-mono text-[11px]">
            Local-first · Playwright + LangGraph + SQLite
          </span>
        </div>
      </footer>
    </div>
  );
}
