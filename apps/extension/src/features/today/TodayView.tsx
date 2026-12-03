import { CalendarDays } from "lucide-react";
import { useCallback } from "react";

import { Card, Empty, ErrorState, Loading, SectionTitle } from "../../components/ui/Bits";
import { useLoad } from "../../hooks/useLoad";
import type { ViewProps } from "../../sidepanel/api";
import type { TaskView } from "../../shared/ops";
import { EmailRow } from "../inbox/EmailRow";
import { TaskItem } from "../tasks/TaskItem";

/** What needs the user today: deadlines, important email, interviews, pending approvals. */
export function TodayView({
  op,
  onSignedOut,
  onOpenEmail,
  onOpenAssistant,
  onOpenCalendar,
  refreshKey,
}: ViewProps & {
  onOpenEmail: (id: string) => void;
  onOpenAssistant: () => void;
  onOpenCalendar?: () => void;
  refreshKey: number;
}) {
  const load = useCallback(() => op("dashboard", {}), [op]);
  const { state, reload, set } = useLoad(load, onSignedOut, [refreshKey]);
  if (state.status === "loading") return <Loading />;
  if (state.status === "error") return <ErrorState code={state.code} onRetry={reload} />;
  const d = state.data;
  const replace = (task: TaskView) => {
    const open = task.status === "suggested" || task.status === "confirmed";
    const fix = (list: TaskView[]) => list.flatMap((t) => (t.id !== task.id ? [t] : open ? [task] : []));
    set({ ...d, overdue: fix(d.overdue), due_today: fix(d.due_today), due_soon: fix(d.due_soon) });
  };
  const deadlines = [...d.overdue, ...d.due_today, ...d.due_soon];
  const attentionIds = new Set(d.needs_attention.map((e) => e.id));
  const important = d.important.filter((e) => !attentionIds.has(e.id));
  const nothing =
    deadlines.length === 0 &&
    d.important.length === 0 &&
    d.upcoming_interviews.length === 0 &&
    d.needs_attention.length === 0 &&
    d.upcoming_events.length === 0;

  return (
    <div className="space-y-5">
      <dl className="grid grid-cols-3 gap-2 text-center">
        <Stat label="Unread" value={d.unread_count} />
        <Stat label="Open tasks" value={d.open_tasks} />
        <Stat label="Applications" value={d.active_applications} />
      </dl>

      {d.pending_approvals > 0 && (
        <button type="button" onClick={onOpenAssistant} className="w-full rounded-[var(--radius-card)] border border-signal bg-signal-soft p-3 text-left">
          <p className="font-medium">
            {d.pending_approvals} action{d.pending_approvals === 1 ? "" : "s"} waiting for your approval
          </p>
          <p className="text-[12px] text-muted">Review drafts, events and inbox suggestions before anything changes.</p>
        </button>
      )}

      {d.needs_attention.length > 0 && (
        <div className="space-y-1">
          <SectionTitle count={d.needs_attention.length}>Needs your attention</SectionTitle>
          <p className="text-[11px] text-muted">Unread or recent email that asks you to act or has a deadline soon.</p>
          <ul className="space-y-0.5">
            {d.needs_attention.map((e) => (
              <EmailRow key={e.id} email={e} onOpen={onOpenEmail} />
            ))}
          </ul>
        </div>
      )}

      {d.upcoming_events.length > 0 && (
        <div className="space-y-2">
          <SectionTitle count={d.upcoming_events.length}>Coming up</SectionTitle>
          <ul className="space-y-1.5">
            {d.upcoming_events.map((ev) => (
              <li key={ev.id}>
                <button
                  type="button"
                  onClick={onOpenCalendar}
                  className="flex w-full items-start gap-2 rounded-[12px] border border-border border-l-4 border-l-signal bg-bg p-2 text-left hover:bg-surface"
                >
                  <CalendarDays aria-hidden size={14} className="mt-0.5 shrink-0 text-signal" />
                  <span className="min-w-0">
                    <span className="block truncate font-medium text-fg">{ev.title}</span>
                    <span className="block text-[11px] text-muted">
                      {new Date(ev.starts_at).toLocaleString(undefined, ev.all_day ? { dateStyle: "medium" } : { dateStyle: "medium", timeStyle: "short" })}
                      {ev.location ? ` · ${ev.location}` : ""}
                      {ev.status === "suggested" ? " · needs confirmation" : ""}
                    </span>
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}

      {deadlines.length > 0 && (
        <div className="space-y-2">
          <SectionTitle count={deadlines.length}>Deadlines</SectionTitle>
          <ul className="space-y-1.5">
            {deadlines.map((t) => (
              <TaskItem key={t.id} task={t} op={op} onChanged={replace} onOpenEmail={onOpenEmail} />
            ))}
          </ul>
        </div>
      )}

      {d.upcoming_interviews.length > 0 && (
        <div className="space-y-2">
          <SectionTitle>Upcoming interviews</SectionTitle>
          {d.upcoming_interviews.map((j) => (
            <Card key={j.id}>
              <p className="font-medium">{j.company}</p>
              {j.next_interview_at && (
                <p className="text-[12px] text-muted">
                  {new Date(j.next_interview_at).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })}
                </p>
              )}
            </Card>
          ))}
        </div>
      )}

      {important.length > 0 && (
        <div className="space-y-1">
          <SectionTitle count={important.length}>Important email</SectionTitle>
          <ul className="space-y-0.5">
            {important.map((e) => (
              <EmailRow key={e.id} email={e} onOpen={onOpenEmail} />
            ))}
          </ul>
        </div>
      )}

      {nothing && <Empty>You're all caught up. Nothing urgent right now.</Empty>}
      {d.suggested_tasks > 0 && (
        <p className="text-[12px] text-muted">RADAR suggested {d.suggested_tasks} task{d.suggested_tasks === 1 ? "" : "s"}: review them in Tasks.</p>
      )}
      {!d.ai_enabled && (
        <p className="text-[11px] text-muted">
          AI summaries are off. Classification, priorities, deadline and event detection still work with RADAR's built-in rules.
        </p>
      )}
    </div>
  );
}

function Stat({ label, value }: { label: string; value: number }) {
  return (
    <div className="rounded-[var(--radius-card)] bg-surface px-2 py-2">
      <dd className="text-[18px] font-semibold tabular-nums">{value}</dd>
      <dt className="text-[11px] text-muted">{label}</dt>
    </div>
  );
}
