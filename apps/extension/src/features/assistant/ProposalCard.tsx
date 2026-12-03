import { AlertTriangle, Archive, CalendarPlus, Check, ExternalLink, FilePen, Trash2, X, type LucideIcon } from "lucide-react";
import { useState } from "react";

import { Button } from "../../components/ui/Button";
import { codeOf } from "../../hooks/useLoad";
import type { OpFn } from "../../sidepanel/api";
import type { ProposalView } from "../../shared/ops";
import { errorMessage, scopeMessage } from "../../utils/format";

function text(v: unknown): string {
  if (Array.isArray(v)) return v.map(String).join(", ");
  return typeof v === "string" ? v : v == null ? "" : JSON.stringify(v);
}

const KIND: Record<
  ProposalView["action_type"],
  { name: string; group: string; icon: LucideIcon; approve: string; done: string; scope: "assistant" | "manage" }
> = {
  create_draft: {
    name: "Gmail draft",
    group: "Draft reply awaiting approval",
    icon: FilePen,
    approve: "Approve & save draft",
    done: "Draft saved in Gmail. Nothing was sent.",
    scope: "assistant",
  },
  create_calendar_event: {
    name: "Calendar event",
    group: "Calendar event awaiting approval",
    icon: CalendarPlus,
    approve: "Approve & add event",
    done: "Event added to your calendar.",
    scope: "assistant",
  },
  archive_emails: {
    name: "Inbox suggestion",
    group: "Inbox suggestion awaiting approval",
    icon: Archive,
    approve: "Approve & archive",
    done: "Archived in Gmail. The emails are still in All Mail.",
    scope: "manage",
  },
  trash_emails: {
    name: "Inbox suggestion",
    group: "Inbox suggestion awaiting approval",
    icon: Trash2,
    approve: "Approve & move to Trash",
    done: "Moved to Gmail's Trash (recoverable for 30 days).",
    scope: "manage",
  },
};

interface PreviewEmail {
  from?: unknown;
  subject?: unknown;
}

/**
 * Human-in-the-loop approval. Shows exactly what will happen (frozen arguments), consequences
 * and warnings. Approving sends the proposal's hash, so the server executes only this content.
 * Ignoring it is also fine: it expires and nothing happens.
 */
export function ProposalCard({
  proposal,
  op,
  onChanged,
  onNeedsPermission,
}: {
  proposal: ProposalView;
  op: OpFn;
  onChanged: (p: ProposalView) => void;
  onNeedsPermission: () => void;
}) {
  const [busy, setBusy] = useState<"approve" | "reject" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const p = proposal;
  const kind = KIND[p.action_type];
  const Icon = kind.icon;
  const inbox = p.action_type === "archive_emails" || p.action_type === "trash_emails";
  const decide = async (decision: "approve" | "reject") => {
    setBusy(decision);
    setError(null);
    try {
      onChanged(
        decision === "approve"
          ? await op("approveAction", { id: p.id, body: { args_hash: p.args_hash } })
          : await op("rejectAction", { id: p.id }),
      );
    } catch (e) {
      const code = codeOf(e);
      if (code === "scope_required") onNeedsPermission();
      setError(code);
    } finally {
      setBusy(null);
    }
  };
  const link = p.result && typeof p.result.link === "string" && p.result.link.startsWith("https://") ? p.result.link : null;
  const emails = inbox && Array.isArray(p.preview.emails) ? (p.preview.emails as PreviewEmail[]) : [];
  const count = typeof p.preview.count === "number" ? p.preview.count : emails.length;

  return (
    <div role="group" aria-label={kind.group} className="space-y-2 rounded-[var(--radius-card)] border border-border bg-bg p-3 shadow-[var(--shadow-card)]">
      <p className="flex items-center gap-1.5 text-[12px] font-semibold text-fg">
        <Icon aria-hidden size={14} />
        {kind.name}
      </p>
      {inbox ? (
        <div className="space-y-1 text-[12px]">
          <p className="font-medium text-fg">{p.summary}</p>
          {typeof p.preview.reason === "string" && <p className="text-muted">Why: {p.preview.reason}</p>}
          <details>
            <summary className="cursor-pointer text-signal">
              Review the {count} email{count === 1 ? "" : "s"}
            </summary>
            <ul className="mt-1 max-h-48 space-y-0.5 overflow-y-auto rounded bg-surface p-1.5">
              {emails.map((e, i) => (
                <li key={i} className="truncate">
                  <span className="text-muted">{text(e.from)}</span> — {text(e.subject) || "(no subject)"}
                </li>
              ))}
              {count > emails.length && <li className="text-muted">…and {count - emails.length} more</li>}
            </ul>
          </details>
        </div>
      ) : (
        <dl className="space-y-1 text-[12px]">
          {Object.entries(p.preview)
            .filter(([, v]) => text(v))
            .map(([k, v]) => (
              <div key={k}>
                <dt className="text-[11px] uppercase tracking-wide text-muted">{k}</dt>
                <dd className={k === "body" ? "whitespace-pre-wrap rounded bg-surface p-2" : ""}>{text(v)}</dd>
              </div>
            ))}
        </dl>
      )}
      <ul className="list-disc pl-4 text-[11px] text-muted">
        {p.consequences.map((c) => (
          <li key={c}>{c}</li>
        ))}
      </ul>
      {p.warnings.map((w) => (
        <p key={w} role="note" className="flex items-start gap-1.5 rounded bg-high/10 p-1.5 text-[12px] text-high">
          <AlertTriangle aria-hidden size={14} className="mt-px shrink-0" />
          {w}
        </p>
      ))}
      {p.status === "pending" ? (
        <div className="flex flex-wrap items-center gap-2">
          <Button variant="primary" disabled={busy !== null} icon={<Check aria-hidden size={14} />} onClick={() => void decide("approve")}>
            {busy === "approve" ? "Working…" : kind.approve}
          </Button>
          <Button disabled={busy !== null} icon={<X aria-hidden size={14} />} onClick={() => void decide("reject")}>
            {inbox ? "Dismiss" : "Reject"}
          </Button>
          {inbox && <span className="text-[11px] text-muted">Or ignore it — nothing happens until you approve.</span>}
        </div>
      ) : (
        <p role="status" className={`text-[12px] font-medium ${p.status === "executed" ? "text-success" : "text-muted"}`}>
          {p.status === "executed" && kind.done}
          {p.status === "rejected" && (inbox ? "Dismissed. Nothing was changed." : "Rejected. Nothing was done.")}
          {p.status === "expired" && "Expired. Nothing was done."}
          {p.status === "failed" && "Google could not complete this action."}
          {link && (
            <a href={link} target="_blank" rel="noreferrer noopener" className="ml-1.5 inline-flex items-center gap-0.5 text-signal hover:underline">
              Open <ExternalLink aria-hidden size={11} />
            </a>
          )}
        </p>
      )}
      {error && (
        <p role="alert" className="text-[12px] text-critical">
          {error === "scope_required"
            ? kind.scope === "manage"
              ? scopeMessage("manage")
              : "Allow RADAR to create drafts and events in Settings first."
            : errorMessage(error)}
        </p>
      )}
    </div>
  );
}
