import type { ReactNode } from "react";

import { errorMessage } from "../../utils/format";
import { Button } from "./Button";

const PRIORITY_STYLE: Record<string, string> = {
  critical: "bg-critical/12 text-critical",
  high: "bg-high/12 text-high",
  medium: "bg-medium/12 text-medium",
  low: "bg-low/12 text-low",
};

export function PriorityBadge({ level }: { level: string | null }) {
  if (!level) return null;
  return (
    <span
      className={`inline-flex shrink-0 items-center rounded-full px-1.5 py-px text-[10px] font-semibold uppercase tracking-wide ${PRIORITY_STYLE[level] ?? PRIORITY_STYLE.low}`}
    >
      {level}
    </span>
  );
}

export const LABEL_NAMES: Record<string, string> = {
  business: "Business",
  customer_support: "Support",
  events: "Events",
  finance: "Finance",
  job_application: "Jobs",
  newsletters: "Newsletters",
  personal: "Personal",
  promotions: "Promotions",
  reminders: "Reminders",
  security_account: "Security",
  travel: "Travel",
};

export function LabelChip({ label, uncertain = false }: { label: string; uncertain?: boolean }) {
  return (
    <span
      title={uncertain ? "RADAR is not sure about this label" : undefined}
      className={`inline-flex items-center rounded-full border px-1.5 py-px text-[10px] ${
        uncertain ? "border-dashed border-border text-muted" : "border-border bg-surface text-fg"
      }`}
    >
      {LABEL_NAMES[label] ?? label}
      {uncertain && "?"}
    </span>
  );
}

export function Card({ children, className = "" }: { children: ReactNode; className?: string }) {
  return (
    <div className={`rounded-[var(--radius-card)] border border-border bg-bg p-3 shadow-[var(--shadow-card)] ${className}`}>
      {children}
    </div>
  );
}

/** Small pill used for flags like "Action needed", "Urgent", "Important". */
export function Flag({ tone, children }: { tone: "urgent" | "action" | "important" | "info"; children: ReactNode }) {
  const style = {
    urgent: "bg-critical/12 text-critical",
    action: "bg-signal-soft text-ink",
    important: "bg-important/20 text-fg",
    info: "bg-surface text-muted",
  }[tone];
  return (
    <span className={`inline-flex shrink-0 items-center rounded-full px-1.5 py-px text-[10px] font-medium ${style}`}>
      {children}
    </span>
  );
}

export function SectionTitle({ children, count }: { children: ReactNode; count?: number }) {
  return (
    <h2 className="flex items-center gap-2 text-[12px] font-semibold uppercase tracking-wide text-muted">
      {children}
      {count !== undefined && <span className="rounded-full bg-surface px-1.5 text-[11px] tabular-nums text-fg">{count}</span>}
    </h2>
  );
}

export function Loading({ what = "" }: { what?: string }) {
  return (
    <p role="status" className="py-8 text-center text-muted">
      Loading{what ? ` ${what}` : ""}…
    </p>
  );
}

export function ErrorState({ code, onRetry }: { code: string; onRetry: () => void }) {
  return (
    <div role="alert" className="py-8 text-center">
      <p className="text-muted">{errorMessage(code)}</p>
      <Button className="mt-3" onClick={onRetry}>
        Try again
      </Button>
    </div>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <p className="py-6 text-center text-[12px] text-muted">{children}</p>;
}
