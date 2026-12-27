import { useEffect, useState } from "react";
import { fetchHealth } from "./services/api";
import type { HealthResponse } from "./types/intelligence";

export function App() {
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    fetchHealth()
      .then((data) => {
        if (active) {
          setHealth(data);
        }
      })
      .catch((err: unknown) => {
        if (active) {
          setError(err instanceof Error ? err.message : "Backend unreachable");
        }
      });
    return () => {
      active = false;
    };
  }, []);

  return (
    <main className="min-h-screen bg-ivory text-charcoal px-6 py-16 md:px-16">
      <div className="mx-auto max-w-4xl border-t border-charcoal/20 pt-10">
        <p className="font-mono text-xs uppercase tracking-[0.18em] text-muted">
          Phase 1 Foundation
        </p>
        <h1 className="mt-4 font-serif text-5xl font-normal text-forest md:text-6xl">
          LeadScope
        </h1>
        <p className="mt-4 max-w-xl text-base leading-relaxed text-muted">
          Autonomous Company Intelligence Agent. Design tokens and API
          foundations are initialized; the interactive research workspace will
          be built in subsequent phases.
        </p>

        <section className="mt-12 border-t border-charcoal/15 pt-6">
          <h2 className="font-serif text-2xl text-charcoal">System Readiness</h2>
          {health ? (
            <dl className="mt-4 grid grid-cols-2 gap-4 font-mono text-xs sm:grid-cols-4">
              <div>
                <dt className="text-muted">API</dt>
                <dd className="mt-1 text-forest">{health.status}</dd>
              </div>
              <div>
                <dt className="text-muted">Database</dt>
                <dd className="mt-1 text-forest">{health.database}</dd>
              </div>
              <div>
                <dt className="text-muted">Provider</dt>
                <dd className="mt-1 text-charcoal">{health.llm_provider}</dd>
              </div>
              <div>
                <dt className="text-muted">Environment</dt>
                <dd className="mt-1 text-charcoal">{health.environment}</dd>
              </div>
            </dl>
          ) : (
            <p className="mt-3 font-mono text-xs text-muted">
              {error ? `Backend offline (${error})` : "Checking backend health..."}
            </p>
          )}
        </section>
      </div>
    </main>
  );
}

export default App;
