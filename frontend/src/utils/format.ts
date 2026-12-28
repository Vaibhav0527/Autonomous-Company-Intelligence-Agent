export const SAMPLE_DOMAINS = ["postman.com", "supabase.com", "vapi.ai"] as const;
export const MIN_PAGES_PER_DOMAIN = 1;
export const MAX_PAGES_PER_DOMAIN = 50;

export function clampMaxPages(value: number): number {
  if (!Number.isFinite(value)) return 10;
  return Math.min(MAX_PAGES_PER_DOMAIN, Math.max(MIN_PAGES_PER_DOMAIN, Math.round(value)));
}

export function parseDomainsInput(raw: string): {
  valid: string[];
  invalid: string[];
  duplicatesRemoved: number;
} {
  const parts = raw
    .split(/[\n,;\s]+/)
    .map((item) => item.trim())
    .filter(Boolean);

  const valid: string[] = [];
  const invalid: string[] = [];
  const seen = new Set<string>();
  let duplicatesRemoved = 0;

  for (const part of parts) {
    let candidate = part.toLowerCase();
    candidate = candidate.replace(/^https?:\/\//, "").split("/")[0].split("?")[0].split("#")[0];
    candidate = candidate.replace(/^www\./, "").replace(/\.+$/, "");

    if (!candidate) continue;

    if (seen.has(candidate)) {
      duplicatesRemoved += 1;
      continue;
    }

    const isLocalOrIp =
      candidate === "localhost" ||
      candidate.endsWith(".local") ||
      candidate.endsWith(".internal") ||
      /^\d{1,3}(\.\d{1,3}){3}$/.test(candidate);
    const isDomainLike =
      /^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$/.test(
        candidate,
      );

    if (isLocalOrIp || !isDomainLike) {
      invalid.push(part);
    } else {
      seen.add(candidate);
      valid.push(candidate);
    }
  }

  return { valid, invalid, duplicatesRemoved };
}

export function formatDurationMs(ms: number | null | undefined): string {
  if (ms === null || ms === undefined || Number.isNaN(ms)) return "—";
  if (ms < 1000) return `${Math.round(ms)}ms`;
  const seconds = ms / 1000;
  if (seconds < 60) return `${seconds.toFixed(1)}s`;
  const mins = Math.floor(seconds / 60);
  const rem = Math.round(seconds % 60);
  return `${mins}m ${rem}s`;
}

export function formatCostUsd(cost: number | null | undefined): string {
  if (cost === null || cost === undefined) return "Unknown";
  if (cost === 0) return "$0.00";
  if (cost < 0.01) return `$${cost.toFixed(5)}`;
  return `$${cost.toFixed(4)}`;
}

export function formatTimestamp(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

export function formatConfidence(score: number | null | undefined): string {
  if (score === null || score === undefined) return "—";
  return `${Math.round(score * 100)}%`;
}

export function loadWorkspacePrefs(): {
  defaultMaxPages: number;
  defaultExternalSearch: boolean;
} {
  try {
    const raw = localStorage.getItem("leadscope_prefs");
    if (!raw) return { defaultMaxPages: 10, defaultExternalSearch: true };
    const parsed = JSON.parse(raw) as {
      defaultMaxPages?: number;
      defaultExternalSearch?: boolean;
    };
    return {
      defaultMaxPages:
        typeof parsed.defaultMaxPages === "number" &&
        parsed.defaultMaxPages >= MIN_PAGES_PER_DOMAIN &&
        parsed.defaultMaxPages <= MAX_PAGES_PER_DOMAIN
          ? clampMaxPages(parsed.defaultMaxPages)
          : 10,
      defaultExternalSearch:
        typeof parsed.defaultExternalSearch === "boolean"
          ? parsed.defaultExternalSearch
          : true,
    };
  } catch {
    return { defaultMaxPages: 10, defaultExternalSearch: true };
  }
}

export function saveWorkspacePrefs(prefs: {
  defaultMaxPages: number;
  defaultExternalSearch: boolean;
}): void {
  try {
    localStorage.setItem("leadscope_prefs", JSON.stringify(prefs));
  } catch {
    // Ignore storage quota errors.
  }
}
