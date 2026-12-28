import { useCallback, useEffect, useState } from "react";
import { MotionConfig } from "framer-motion";

import { fetchConfigStatus } from "./services/api";
import type { ConfigStatusResponse } from "./types/intelligence";
import { AppShell, type NavSection } from "./layouts/AppShell";
import { HomePage } from "./pages/HomePage";
import { WorkspacePage } from "./pages/WorkspacePage";
import { ResultsPage } from "./pages/ResultsPage";
import { CompanyPage } from "./pages/CompanyPage";
import { HistoryPage } from "./pages/HistoryPage";
import { AnalyticsPage } from "./pages/AnalyticsPage";
import { SettingsPage } from "./pages/SettingsPage";

interface ParsedRoute {
  section: NavSection;
  jobId: string | null;
  resultId: number | null;
}

function parseHashRoute(hash: string): ParsedRoute {
  const clean = hash.replace(/^#/, "") || "/";
  const parts = clean.split("/").filter(Boolean);
  if (parts.length === 0) {
    return { section: "home", jobId: null, resultId: null };
  }
  if (parts[0] === "workspace") {
    return { section: "workspace", jobId: parts[1] || null, resultId: null };
  }
  if (parts[0] === "results") {
    return { section: "results", jobId: parts[1] || null, resultId: null };
  }
  if (parts[0] === "companies" && parts[1] && /^\d+$/.test(parts[1])) {
    return { section: "company", jobId: null, resultId: Number(parts[1]) };
  }
  if (parts[0] === "history") {
    return { section: "history", jobId: null, resultId: null };
  }
  if (parts[0] === "analytics") {
    return { section: "analytics", jobId: null, resultId: null };
  }
  if (parts[0] === "settings") {
    return { section: "settings", jobId: null, resultId: null };
  }
  return { section: "home", jobId: null, resultId: null };
}

export function App() {
  const [route, setRoute] = useState<ParsedRoute>(() =>
    parseHashRoute(window.location.hash),
  );
  const [activeJobId, setActiveJobId] = useState<string | null>(
    () => parseHashRoute(window.location.hash).jobId,
  );
  const [configStatus, setConfigStatus] = useState<ConfigStatusResponse | null>(null);
  const [backendOffline, setBackendOffline] = useState(false);

  const loadConfig = useCallback(async () => {
    try {
      const status = await fetchConfigStatus();
      setConfigStatus(status);
      setBackendOffline(false);
    } catch {
      setBackendOffline(true);
    }
  }, []);

  useEffect(() => {
    void loadConfig();
  }, [loadConfig]);

  useEffect(() => {
    const onHashChange = () => {
      const parsed = parseHashRoute(window.location.hash);
      setRoute(parsed);
      if (parsed.jobId) {
        setActiveJobId(parsed.jobId);
      }
    };
    window.addEventListener("hashchange", onHashChange);
    return () => window.removeEventListener("hashchange", onHashChange);
  }, []);

  const navigate = useCallback((path: string) => {
    window.location.hash = path;
    const parsed = parseHashRoute(path);
    setRoute(parsed);
    if (parsed.jobId) {
      setActiveJobId(parsed.jobId);
    }
  }, []);

  const handleJobCreated = useCallback(
    (jobId: string) => {
      setActiveJobId(jobId);
      navigate(`#/workspace/${jobId}`);
    },
    [navigate],
  );

  return (
    <MotionConfig reducedMotion="user">
      <AppShell
        activeSection={route.section}
        onNavigate={navigate}
        configStatus={configStatus}
        backendOffline={backendOffline}
      >
        {route.section === "home" && (
          <HomePage
            configStatus={configStatus}
            onJobCreated={handleJobCreated}
            onNavigate={navigate}
          />
        )}
        {route.section === "workspace" && (
          <WorkspacePage
            activeJobId={route.jobId ?? activeJobId}
            onSelectJob={(id) => {
              setActiveJobId(id);
              navigate(`#/workspace/${id}`);
            }}
            onOpenResults={(id) => navigate(`#/results/${id}`)}
            onOpenHistory={() => navigate("#/history")}
          />
        )}
        {route.section === "results" && (
          <ResultsPage
            key={route.jobId ?? activeJobId}
            selectedJobId={route.jobId ?? activeJobId}
            onSelectJob={(id) => {
              setActiveJobId(id);
              navigate(`#/results/${id}`);
            }}
            onOpenCompany={(resId) => navigate(`#/companies/${resId}`)}
            onOpenWorkspace={(id) => navigate(`#/workspace/${id}`)}
          />
        )}
        {route.section === "company" && route.resultId !== null && (
          <CompanyPage
            resultId={route.resultId}
            onBackToResults={(jobId) =>
              navigate(jobId ? `#/results/${jobId}` : "#/results")
            }
          />
        )}
        {route.section === "history" && (
          <HistoryPage
            onOpenWorkspace={(id) => navigate(`#/workspace/${id}`)}
            onOpenResults={(id) => navigate(`#/results/${id}`)}
          />
        )}
        {route.section === "analytics" && <AnalyticsPage />}
        {route.section === "settings" && (
          <SettingsPage configStatus={configStatus} onRefreshStatus={loadConfig} />
        )}
      </AppShell>
    </MotionConfig>
  );
}

export default App;
