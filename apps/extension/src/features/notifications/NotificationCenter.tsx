import {
  AlarmClock,
  BellOff,
  CalendarDays,
  CheckCheck,
  Info,
  ListChecks,
  Mail,
  Sparkles,
  Trash2,
  X,
  type LucideIcon,
} from "lucide-react";
import { useCallback, useState } from "react";

import { Button } from "../../components/ui/Button";
import { Empty, ErrorState, Loading } from "../../components/ui/Bits";
import { codeOf, useLoad } from "../../hooks/useLoad";
import type { ViewProps } from "../../sidepanel/api";
import type { NotificationView, ProposalView } from "../../shared/ops";
import { errorMessage, relativeTime } from "../../utils/format";
import { ProposalCard } from "../assistant/ProposalCard";

const CATEGORY: Record<NotificationView["category"], { name: string; icon: LucideIcon; tint: string }> = {
  email: { name: "Important email", icon: Mail, tint: "text-critical" },
  task: { name: "Task", icon: ListChecks, tint: "text-signal" },
  event: { name: "Calendar", icon: CalendarDays, tint: "text-signal" },
  reminder: { name: "Reminder", icon: AlarmClock, tint: "text-medium" },
  suggestion: { name: "Needs approval", icon: Sparkles, tint: "text-important" },
  cleanup: { name: "Cleanup", icon: Trash2, tint: "text-muted" },
  system: { name: "RADAR", icon: Info, tint: "text-muted" },
};

export type NavigateTarget =
  | { kind: "email"; id: string }
  | { kind: "tasks" }
  | { kind: "calendar" }
  | { kind: "settings" };

export function targetFor(n: NotificationView): NavigateTarget | null {
  if (n.ref_type === "email" && n.ref_id) return { kind: "email", id: n.ref_id };
  if (n.ref_type === "task") return { kind: "tasks" };
  if (n.ref_type === "calendar_entry") return { kind: "calendar" };
  if (n.ref_type === "cleanup_run") return { kind: "settings" };
  if (n.ref_type === "job_application") return { kind: "calendar" };
  return null;
}

/** Notification Center: recent RADAR notifications with categories, time and read state. */
export function NotificationCenter({
  op,
  onSignedOut,
  onNavigate,
  onUnreadChange,
  onNeedsPermission,
}: ViewProps & {
  onNavigate: (target: NavigateTarget) => void;
  onUnreadChange: (unread: number) => void;
  onNeedsPermission: () => void;
}) {
  const [unreadOnly, setUnreadOnly] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // Decisions made here (approve/dismiss) — kept apart so list updates can never revert them.
  const [decided, setDecided] = useState<Record<string, ProposalView>>({});
  const load = useCallback(async () => {
    const [center, pending] = await Promise.all([
      op("notificationCenter", { query: { unread_only: unreadOnly } }),
      op("pendingActions", {}),
    ]);
    onUnreadChange(center.unread);
    return { ...center, proposals: pending.items };
  }, [op, unreadOnly, onUnreadChange]);
  const { state, reload, set } = useLoad(load, onSignedOut, [unreadOnly]);

  const apply = (unread: number, patch: (items: NotificationView[]) => NotificationView[]) => {
    if (state.status !== "ready") return;
    onUnreadChange(unread);
    set({ ...state.data, unread, items: patch(state.data.items) });
  };
  const run = async (fn: () => Promise<void>) => {
    setError(null);
    try {
      await fn();
    } catch (e) {
      if (codeOf(e) === "signed_out") onSignedOut();
      else setError(codeOf(e));
    }
  };
  const markRead = (ids: string[] | "all", unread = false) =>
    run(async () => {
      const body = ids === "all" ? { all: true } : { ids, unread };
      const r = await op("markNotificationsRead", { body });
      apply(r.unread, (items) => items.map((n) => (ids === "all" || ids.includes(n.id) ? { ...n, read: !unread } : n)));
    });
  const dismiss = (ids: string[] | "all") =>
    run(async () => {
      const r = await op("dismissNotifications", { body: ids === "all" ? { all: true } : { ids } });
      apply(r.unread, (items) => (ids === "all" ? [] : items.filter((n) => !ids.includes(n.id))));
    });
  const open = (n: NotificationView) => {
    if (!n.read) void markRead([n.id]);
    const target = targetFor(n);
    if (target) onNavigate(target);
  };

  if (state.status === "loading") return <Loading what="notifications" />;
  if (state.status === "error") return <ErrorState code={state.code} onRetry={reload} />;
  const { items, unread, proposals } = state.data;
  const proposalFor = (n: NotificationView): ProposalView | undefined => {
    if (n.ref_type !== "action_proposal" || !n.ref_id) return undefined;
    return decided[n.ref_id] ?? proposals.find((p) => p.id === n.ref_id);
  };

  return (
    <section aria-labelledby="notifications-title" className="space-y-3">
      <div className="flex items-center justify-between gap-2">
        <h1 id="notifications-title" className="text-[18px] font-medium">
          Notifications {unread > 0 && <span className="text-[13px] font-normal text-muted">· {unread} unread</span>}
        </h1>
        <label className="flex items-center gap-1.5 text-[12px] text-muted">
          <input type="checkbox" checked={unreadOnly} onChange={(e) => setUnreadOnly(e.target.checked)} />
          Unread only
        </label>
      </div>
      {items.length > 0 && (
        <div className="flex gap-1.5">
          <Button variant="ghost" className="py-1 text-[12px]" disabled={unread === 0} icon={<CheckCheck aria-hidden size={13} />} onClick={() => void markRead("all")}>
            Mark all as read
          </Button>
          <Button variant="ghost" className="py-1 text-[12px]" icon={<BellOff aria-hidden size={13} />} onClick={() => void dismiss("all")}>
            Clear all
          </Button>
        </div>
      )}
      {error && (
        <p role="alert" className="text-[12px] text-critical">
          {errorMessage(error)}
        </p>
      )}
      {items.length === 0 ? (
        <Empty>{unreadOnly ? "No unread notifications." : "You're all caught up. New deadlines, events and important email appear here."}</Empty>
      ) : (
        <ul aria-label="Notifications" className="space-y-1.5">
          {items.map((n) => {
            const c = CATEGORY[n.category];
            const Icon = c.icon;
            const proposal = proposalFor(n);
            return (
              <li key={n.id} className={`rounded-[12px] border p-2.5 ${n.read ? "border-border bg-bg" : "border-signal/40 bg-signal-soft/30"}`}>
                <div className="flex items-start gap-2">
                  <Icon aria-hidden size={16} className={`mt-0.5 shrink-0 ${c.tint}`} />
                  <button type="button" onClick={() => open(n)} className="min-w-0 flex-1 text-left" aria-label={`${n.title}: ${n.body}`}>
                    <p className="flex items-center gap-1.5">
                      {!n.read && <span aria-label="Unread" className="h-1.5 w-1.5 shrink-0 rounded-full bg-signal" />}
                      <span className={`truncate ${n.read ? "text-fg" : "font-semibold text-fg"}`}>{n.title}</span>
                    </p>
                    <p className="line-clamp-2 text-[12px] text-muted">{n.body}</p>
                    <p className="mt-0.5 text-[11px] text-muted">
                      {c.name} · <time dateTime={n.created_at}>{relativeTime(n.created_at)}</time>
                    </p>
                  </button>
                  <div className="flex shrink-0 flex-col gap-0.5">
                    <button
                      type="button"
                      aria-label={n.read ? `Mark "${n.title}" as unread` : `Mark "${n.title}" as read`}
                      title={n.read ? "Mark as unread" : "Mark as read"}
                      onClick={() => void markRead([n.id], n.read)}
                      className="rounded-full p-1 text-muted hover:bg-surface hover:text-fg"
                    >
                      <CheckCheck aria-hidden size={14} />
                    </button>
                    <button
                      type="button"
                      aria-label={`Dismiss "${n.title}"`}
                      title="Dismiss"
                      onClick={() => void dismiss([n.id])}
                      className="rounded-full p-1 text-muted hover:bg-surface hover:text-fg"
                    >
                      <X aria-hidden size={14} />
                    </button>
                  </div>
                </div>
                {proposal && (
                  <div className="mt-2">
                    <ProposalCard
                      proposal={proposal}
                      op={op}
                      onNeedsPermission={onNeedsPermission}
                      onChanged={(p) => {
                        setDecided((d) => ({ ...d, [p.id]: p }));
                        if (!n.read) void markRead([n.id]);
                      }}
                    />
                  </div>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
