import {
  AlertCircle,
  Ban,
  CheckCircle2,
  Clock,
  Loader2,
  PauseCircle,
} from "lucide-react";

const STATUS_STYLES: Record<
  string,
  { bg: string; border: string; text: string; label: string; icon: "ok" | "spin" | "warn" | "err" | "wait" | "cancel" }
> = {
  completed: {
    bg: "bg-sage/20",
    border: "border-forest/30",
    text: "text-forest",
    label: "Completed",
    icon: "ok",
  },
  running: {
    bg: "bg-teal/10",
    border: "border-teal/30",
    text: "text-teal",
    label: "Running",
    icon: "spin",
  },
  crawling: {
    bg: "bg-teal/10",
    border: "border-teal/30",
    text: "text-teal",
    label: "Crawling",
    icon: "spin",
  },
  discovering: {
    bg: "bg-teal/10",
    border: "border-teal/30",
    text: "text-teal",
    label: "Discovering",
    icon: "spin",
  },
  extracting: {
    bg: "bg-teal/10",
    border: "border-teal/30",
    text: "text-teal",
    label: "Extracting",
    icon: "spin",
  },
  queued: {
    bg: "bg-sand/70",
    border: "border-charcoal/20",
    text: "text-charcoal",
    label: "Queued",
    icon: "wait",
  },
  pending: {
    bg: "bg-sand/70",
    border: "border-charcoal/20",
    text: "text-charcoal",
    label: "Pending",
    icon: "wait",
  },
  partial_failure: {
    bg: "bg-rose/35",
    border: "border-charcoal/25",
    text: "text-charcoal",
    label: "Partial Failure",
    icon: "warn",
  },
  incomplete: {
    bg: "bg-rose/35",
    border: "border-charcoal/25",
    text: "text-charcoal",
    label: "Incomplete",
    icon: "warn",
  },
  failed: {
    bg: "bg-rose/50",
    border: "border-charcoal/35",
    text: "text-charcoal",
    label: "Failed",
    icon: "err",
  },
  cancelled: {
    bg: "bg-sand",
    border: "border-muted/40",
    text: "text-muted",
    label: "Cancelled",
    icon: "cancel",
  },
  interrupted: {
    bg: "bg-rose/35",
    border: "border-charcoal/25",
    text: "text-charcoal",
    label: "Interrupted",
    icon: "warn",
  },
};

export function StatusBadge({ status }: { status: string }) {
  const cfg = STATUS_STYLES[status] ?? {
    bg: "bg-sand/60",
    border: "border-charcoal/20",
    text: "text-charcoal",
    label: status,
    icon: "wait",
  };

  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-[2px] border px-2 py-0.5 font-mono text-[11px] uppercase tracking-wider ${cfg.bg} ${cfg.border} ${cfg.text}`}
    >
      {cfg.icon === "ok" && <CheckCircle2 className="h-3 w-3 shrink-0" aria-hidden="true" />}
      {cfg.icon === "spin" && (
        <Loader2 className="h-3 w-3 shrink-0 animate-spin" aria-hidden="true" />
      )}
      {cfg.icon === "warn" && <AlertCircle className="h-3 w-3 shrink-0" aria-hidden="true" />}
      {cfg.icon === "err" && <AlertCircle className="h-3 w-3 shrink-0" aria-hidden="true" />}
      {cfg.icon === "wait" && <Clock className="h-3 w-3 shrink-0" aria-hidden="true" />}
      {cfg.icon === "cancel" && <Ban className="h-3 w-3 shrink-0" aria-hidden="true" />}
      <span>{cfg.label}</span>
    </span>
  );
}

export function AvailabilityBadge({ value }: { value: string }) {
  if (value === "available") {
    return (
      <span className="inline-flex items-center gap-1 rounded-[2px] border border-forest/25 bg-sage/20 px-1.5 py-0.5 font-mono text-[10px] uppercase tracking-wider text-forest">
        Verified
      </span>
    );
  }
  if (value === "confirmed_empty") {
    return (
      <span className="inline-flex items-center gap-1 rounded-[2px] border border-charcoal/20 bg-sand/80 px-1.5 py-0.5 font-mono text-[10px] uppercase tracking-wider text-muted">
        <PauseCircle className="h-2.5 w-2.5" aria-hidden="true" />
        Confirmed Empty
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 rounded-[2px] border border-charcoal/25 bg-rose/35 px-1.5 py-0.5 font-mono text-[10px] uppercase tracking-wider text-charcoal">
      Unavailable
    </span>
  );
}
