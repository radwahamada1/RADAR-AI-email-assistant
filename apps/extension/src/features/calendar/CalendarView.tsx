import { CalendarPlus, ChevronLeft, ChevronRight, Clock, Flag as FlagIcon, MapPin, Plus } from "lucide-react";
import { useCallback, useMemo, useState, type FormEvent } from "react";

import { Button } from "../../components/ui/Button";
import { Empty, ErrorState, Flag, Loading, SectionTitle } from "../../components/ui/Bits";
import { codeOf, useLoad } from "../../hooks/useLoad";
import type { ViewProps } from "../../sidepanel/api";
import type { CalendarEntryView, TaskView } from "../../shared/ops";
import { errorMessage } from "../../utils/format";
import { localInput } from "../tasks/TaskItem";

export type CalendarMode = "month" | "week";
const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

// --- date helpers (local time; weeks start on Monday) ----------------------------------------

export function startOfDay(d: Date): Date {
  return new Date(d.getFullYear(), d.getMonth(), d.getDate());
}
export function addDays(d: Date, n: number): Date {
  return new Date(d.getFullYear(), d.getMonth(), d.getDate() + n);
}
export function startOfWeek(d: Date): Date {
  const day = (d.getDay() + 6) % 7; // Monday = 0
  return addDays(startOfDay(d), -day);
}
export function dayKey(d: Date): string {
  return `${d.getFullYear()}-${d.getMonth() + 1}-${d.getDate()}`;
}

/** Visible range: 6 full weeks for a month (grid), 7 days for a week. */
export function visibleRange(mode: CalendarMode, anchor: Date): { start: Date; end: Date; days: Date[] } {
  const start = mode === "week" ? startOfWeek(anchor) : startOfWeek(new Date(anchor.getFullYear(), anchor.getMonth(), 1));
  const count = mode === "week" ? 7 : 42;
  const days = Array.from({ length: count }, (_, i) => addDays(start, i));
  return { start, end: addDays(start, count), days };
}

type Item =
  | { type: "event"; at: Date; entry: CalendarEntryView }
  | { type: "deadline"; at: Date; task: TaskView };

function timeLabel(iso: string, allDay: boolean): string {
  if (allDay) return "All day";
  return new Date(iso).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
}

/** RADAR calendar: events/meetings found in email plus task deadlines (shown, not merged). */
export function CalendarView({
  op,
  onSignedOut,
  onOpenEmail,
  defaultMode = "month",
  now = new Date(),
}: ViewProps & { onOpenEmail: (id: string) => void; defaultMode?: CalendarMode; now?: Date }) {
  const [mode, setMode] = useState<CalendarMode>(defaultMode);
  const [anchor, setAnchor] = useState<Date>(startOfDay(now));
  const [selected, setSelected] = useState<Date>(startOfDay(now));
  const [adding, setAdding] = useState(false);
  const range = useMemo(() => visibleRange(mode, anchor), [mode, anchor]);
  const load = useCallback(
    () => op("calendar", { query: { start: range.start.toISOString(), end: range.end.toISOString() } }),
    [op, range],
  );
  const { state, reload, set } = useLoad(load, onSignedOut, [range.start.getTime(), mode]);

  const byDay = useMemo(() => {
    const map = new Map<string, Item[]>();
    if (state.status !== "ready") return map;
    const push = (d: Date, item: Item) => {
      const k = dayKey(d);
      map.set(k, [...(map.get(k) ?? []), item]);
    };
    for (const entry of state.data.entries) push(new Date(entry.starts_at), { type: "event", at: new Date(entry.starts_at), entry });
    for (const task of state.data.deadlines) if (task.due_at) push(new Date(task.due_at), { type: "deadline", at: new Date(task.due_at), task });
    for (const list of map.values()) list.sort((a, b) => a.at.getTime() - b.at.getTime());
    return map;
  }, [state]);

  const move = (dir: -1 | 1) => {
    const next = mode === "week" ? addDays(anchor, 7 * dir) : new Date(anchor.getFullYear(), anchor.getMonth() + dir, 1);
    setAnchor(next);
    setSelected(mode === "week" ? startOfWeek(next) : next);
  };
  const title =
    mode === "month"
      ? anchor.toLocaleDateString(undefined, { month: "long", year: "numeric" })
      : `${range.days[0]?.toLocaleDateString(undefined, { day: "numeric", month: "short" })} – ${range.days[6]?.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" })}`;

  const replaceEntry = (entry: CalendarEntryView) =>
    state.status === "ready" && set({ ...state.data, entries: state.data.entries.map((e) => (e.id === entry.id ? entry : e)) });
  const removeEntry = (id: string) =>
    state.status === "ready" && set({ ...state.data, entries: state.data.entries.filter((e) => e.id !== id) });

  return (
    <section aria-labelledby="calendar-title" className="space-y-3">
      <div className="flex items-center justify-between gap-2">
        <h1 id="calendar-title" className="text-[18px] font-medium">
          Calendar
        </h1>
        <div role="group" aria-label="Calendar view" className="flex rounded-full border border-border p-0.5 text-[12px]">
          {(["month", "week"] as const).map((m) => (
            <button
              key={m}
              type="button"
              aria-pressed={mode === m}
              onClick={() => setMode(m)}
              className={`rounded-full px-3 py-0.5 ${mode === m ? "bg-signal-soft font-medium text-ink" : "text-muted hover:text-fg"}`}
            >
              {m === "month" ? "Month" : "Week"}
            </button>
          ))}
        </div>
      </div>

      <div className="flex items-center justify-between">
        <div className="flex items-center gap-1">
          <button type="button" aria-label="Previous" onClick={() => move(-1)} className="rounded-full p-1 text-muted hover:bg-surface hover:text-fg">
            <ChevronLeft aria-hidden size={18} />
          </button>
          <button type="button" aria-label="Next" onClick={() => move(1)} className="rounded-full p-1 text-muted hover:bg-surface hover:text-fg">
            <ChevronRight aria-hidden size={18} />
          </button>
          <span aria-live="polite" className="ml-1 font-medium text-fg">
            {title}
          </span>
        </div>
        <div className="flex gap-1">
          <Button
            variant="ghost"
            className="py-1 text-[12px]"
            onClick={() => {
              setAnchor(startOfDay(now));
              setSelected(startOfDay(now));
            }}
          >
            Today
          </Button>
          <Button variant="tonal" className="py-1 text-[12px]" icon={<Plus aria-hidden size={13} />} onClick={() => setAdding((v) => !v)}>
            New
          </Button>
        </div>
      </div>

      {adding && (
        <NewEntryForm
          op={op}
          day={selected}
          onCreated={(entry) => {
            setAdding(false);
            if (state.status === "ready") set({ ...state.data, entries: [...state.data.entries, entry] });
          }}
          onCancel={() => setAdding(false)}
        />
      )}

      {state.status === "loading" && <Loading what="calendar" />}
      {state.status === "error" && <ErrorState code={state.code} onRetry={reload} />}

      {state.status === "ready" && mode === "month" && (
        <div role="grid" aria-label={title} className="rounded-[12px] border border-border bg-bg p-1">
          <div role="row" className="grid grid-cols-7 text-center text-[10px] font-medium uppercase text-muted">
            {WEEKDAYS.map((w) => (
              <span role="columnheader" key={w} className="py-1">
                {w}
              </span>
            ))}
          </div>
          <div className="grid grid-cols-7 gap-px">
            {range.days.map((d) => {
              const items = byDay.get(dayKey(d)) ?? [];
              const inMonth = d.getMonth() === anchor.getMonth();
              const isToday = dayKey(d) === dayKey(now);
              const isSelected = dayKey(d) === dayKey(selected);
              const events = items.filter((i) => i.type === "event").length;
              const deadlines = items.length - events;
              return (
                <button
                  key={dayKey(d)}
                  type="button"
                  role="gridcell"
                  aria-selected={isSelected}
                  aria-label={`${d.toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" })}${items.length ? `, ${items.length} item${items.length === 1 ? "" : "s"}` : ""}`}
                  onClick={() => setSelected(d)}
                  className={`flex h-11 flex-col items-center justify-start rounded-[8px] pt-1 text-[12px] ${
                    isSelected ? "bg-signal-soft" : "hover:bg-surface"
                  } ${inMonth ? "text-fg" : "text-muted/60"}`}
                >
                  <span
                    className={`flex h-5 w-5 items-center justify-center rounded-full tabular-nums ${
                      isToday ? "bg-signal font-semibold text-on-signal" : ""
                    }`}
                  >
                    {d.getDate()}
                  </span>
                  <span aria-hidden="true" className="mt-0.5 flex gap-0.5">
                    {events > 0 && <span className="h-1.5 w-1.5 rounded-full bg-signal" />}
                    {deadlines > 0 && <span className="h-1.5 w-1.5 rounded-full bg-critical" />}
                  </span>
                </button>
              );
            })}
          </div>
        </div>
      )}

      {state.status === "ready" && (
        <div className="space-y-3">
          {(mode === "week" ? range.days : [selected]).map((d) => {
            const items = byDay.get(dayKey(d)) ?? [];
            if (mode === "week" && items.length === 0) {
              return (
                <div key={dayKey(d)} className="flex items-baseline gap-2 text-[12px] text-muted">
                  <span className="w-20 font-medium">{d.toLocaleDateString(undefined, { weekday: "short", day: "numeric" })}</span>
                  <span>Nothing scheduled</span>
                </div>
              );
            }
            return (
              <div key={dayKey(d)} className="space-y-1.5">
                <SectionTitle count={items.length}>
                  {d.toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" })}
                </SectionTitle>
                {items.length === 0 ? (
                  <Empty>Nothing on this day.</Empty>
                ) : (
                  <ul className="space-y-1.5">
                    {items.map((item) =>
                      item.type === "event" ? (
                        <EntryItem
                          key={item.entry.id}
                          entry={item.entry}
                          op={op}
                          onChanged={replaceEntry}
                          onDeleted={removeEntry}
                          onOpenEmail={onOpenEmail}
                        />
                      ) : (
                        <DeadlineItem key={item.task.id} task={item.task} onOpenEmail={onOpenEmail} />
                      ),
                    )}
                  </ul>
                )}
              </div>
            );
          })}
          <p className="flex items-center gap-3 text-[11px] text-muted">
            <span className="flex items-center gap-1">
              <span className="h-2 w-2 rounded-full bg-signal" /> Event
            </span>
            <span className="flex items-center gap-1">
              <span className="h-2 w-2 rounded-full bg-critical" /> Task deadline
            </span>
          </p>
        </div>
      )}
    </section>
  );
}

function DeadlineItem({ task, onOpenEmail }: { task: TaskView; onOpenEmail: (id: string) => void }) {
  return (
    <li className="flex items-start gap-2 rounded-[12px] border border-border border-l-4 border-l-critical bg-bg p-2">
      <FlagIcon aria-hidden size={14} className="mt-0.5 shrink-0 text-critical" />
      <div className="min-w-0">
        <p className={`font-medium ${task.status === "done" ? "text-muted line-through" : "text-fg"}`}>{task.title}</p>
        <p className="text-[11px] text-muted">
          Deadline{task.due_at && task.due_precision === "datetime" ? ` · ${timeLabel(task.due_at, false)}` : ""}
          {task.status === "suggested" ? " · needs confirmation" : ""}
        </p>
        {task.source_email_id && (
          <button type="button" className="truncate text-[11px] text-signal hover:underline" onClick={() => onOpenEmail(task.source_email_id as string)}>
            From: {task.source_subject || "an email"}
          </button>
        )}
      </div>
    </li>
  );
}

function EntryItem({
  entry,
  op,
  onChanged,
  onDeleted,
  onOpenEmail,
}: {
  entry: CalendarEntryView;
  op: ViewProps["op"];
  onChanged: (e: CalendarEntryView) => void;
  onDeleted: (id: string) => void;
  onOpenEmail: (id: string) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [editing, setEditing] = useState(false);
  const [title, setTitle] = useState(entry.title);
  const [start, setStart] = useState(localInput(entry.starts_at));
  const [end, setEnd] = useState(localInput(entry.ends_at));
  const [location, setLocation] = useState(entry.location ?? "");

  const call = async (fn: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    try {
      await fn();
    } catch (e) {
      setError(codeOf(e));
    } finally {
      setBusy(false);
    }
  };
  const save = (ev: FormEvent) => {
    ev.preventDefault();
    void call(async () => {
      onChanged(
        await op("updateCalendarEntry", {
          id: entry.id,
          body: {
            title: title.trim() || entry.title,
            starts_at: new Date(start).toISOString(),
            ends_at: end ? new Date(end).toISOString() : null,
            location: location.trim() || null,
            all_day: false,
          },
        }),
      );
      setEditing(false);
    });
  };
  const suggested = entry.status === "suggested";
  return (
    <li className="rounded-[12px] border border-border border-l-4 border-l-signal bg-bg p-2">
      {!editing ? (
        <>
          <div className="flex items-start justify-between gap-2">
            <p className="font-medium text-fg">{entry.title}</p>
            <Flag tone={suggested ? "important" : "info"}>{suggested ? "Confirm?" : entry.kind}</Flag>
          </div>
          <p className="mt-0.5 flex flex-wrap items-center gap-x-3 text-[11px] text-muted">
            <span className="inline-flex items-center gap-1">
              <Clock aria-hidden size={11} />
              {timeLabel(entry.starts_at, entry.all_day)}
              {entry.ends_at && !entry.all_day ? `–${timeLabel(entry.ends_at, false)}` : ""}
            </span>
            {entry.location && (
              <span className="inline-flex items-center gap-1">
                <MapPin aria-hidden size={11} />
                {entry.location}
              </span>
            )}
          </p>
          {entry.source_email_id && (
            <button type="button" className="mt-0.5 block truncate text-[11px] text-signal hover:underline" onClick={() => onOpenEmail(entry.source_email_id as string)}>
              From: {entry.source_subject || "an email"}
            </button>
          )}
          {suggested && entry.evidence && <p className="mt-1 line-clamp-2 text-[11px] italic text-muted">“{entry.evidence}”</p>}
          <div className="mt-1.5 flex flex-wrap gap-1">
            {suggested && (
              <Button
                variant="tonal"
                className="py-0.5 text-[11px]"
                disabled={busy}
                onClick={() => void call(async () => onChanged(await op("updateCalendarEntry", { id: entry.id, body: { status: "confirmed" } })))}
              >
                Add to calendar
              </Button>
            )}
            <Button variant="ghost" className="py-0.5 text-[11px]" disabled={busy} onClick={() => setEditing(true)}>
              Edit
            </Button>
            {!entry.google_event_id && (
              <Button
                variant="ghost"
                className="py-0.5 text-[11px]"
                disabled={busy}
                icon={<CalendarPlus aria-hidden size={12} />}
                onClick={() =>
                  void call(async () => {
                    await op("calendarToGoogle", { id: entry.id });
                    setNotice("Proposed — approve it in Today → Approvals to add it to Google Calendar.");
                  })
                }
              >
                Google Calendar
              </Button>
            )}
            <Button
              variant="ghost"
              className="py-0.5 text-[11px]"
              disabled={busy}
              aria-label={`Delete ${entry.title}`}
              onClick={() =>
                void call(async () => {
                  await op("deleteCalendarEntry", { id: entry.id });
                  onDeleted(entry.id);
                })
              }
            >
              Delete
            </Button>
          </div>
        </>
      ) : (
        <form onSubmit={save} className="space-y-1.5" aria-label={`Edit ${entry.title}`}>
          <input aria-label="Event title" value={title} maxLength={200} onChange={(e) => setTitle(e.target.value)} className="w-full rounded-[8px] border border-border px-2 py-1" />
          <div className="grid grid-cols-2 gap-1.5">
            <input aria-label="Starts" type="datetime-local" required value={start} onChange={(e) => setStart(e.target.value)} className="rounded-[8px] border border-border px-1.5 py-1 text-[12px]" />
            <input aria-label="Ends" type="datetime-local" value={end} onChange={(e) => setEnd(e.target.value)} className="rounded-[8px] border border-border px-1.5 py-1 text-[12px]" />
          </div>
          <input aria-label="Location" value={location} maxLength={200} placeholder="Location" onChange={(e) => setLocation(e.target.value)} className="w-full rounded-[8px] border border-border px-2 py-1 text-[12px]" />
          <div className="flex gap-1.5">
            <Button type="submit" variant="primary" className="py-1 text-[12px]" disabled={busy}>
              Save
            </Button>
            <Button className="py-1 text-[12px]" onClick={() => setEditing(false)}>
              Cancel
            </Button>
          </div>
        </form>
      )}
      {notice && <p role="status" className="mt-1 text-[11px] text-success">{notice}</p>}
      {error && (
        <p role="alert" className="mt-1 text-[12px] text-critical">
          {errorMessage(error)}
        </p>
      )}
    </li>
  );
}

function NewEntryForm({
  op,
  day,
  onCreated,
  onCancel,
}: {
  op: ViewProps["op"];
  day: Date;
  onCreated: (e: CalendarEntryView) => void;
  onCancel: () => void;
}) {
  const at9 = new Date(day.getFullYear(), day.getMonth(), day.getDate(), 9, 0);
  const [title, setTitle] = useState("");
  const [start, setStart] = useState(localInput(at9.toISOString()));
  const [end, setEnd] = useState(localInput(new Date(at9.getTime() + 3_600_000).toISOString()));
  const [location, setLocation] = useState("");
  const [error, setError] = useState<string | null>(null);
  const submit = async (ev: FormEvent) => {
    ev.preventDefault();
    if (!title.trim()) return;
    setError(null);
    try {
      onCreated(
        await op("createCalendarEntry", {
          body: {
            title: title.trim(),
            starts_at: new Date(start).toISOString(),
            ends_at: end ? new Date(end).toISOString() : null,
            location: location.trim() || null,
          },
        }),
      );
    } catch (e) {
      setError(codeOf(e));
    }
  };
  return (
    <form onSubmit={(e) => void submit(e)} aria-label="New calendar entry" className="space-y-1.5 rounded-[12px] border border-border bg-bg p-2">
      <input aria-label="Title" required value={title} maxLength={200} placeholder="Add title" onChange={(e) => setTitle(e.target.value)} className="w-full rounded-[8px] border border-border px-2 py-1" />
      <div className="grid grid-cols-2 gap-1.5">
        <input aria-label="Starts" type="datetime-local" required value={start} onChange={(e) => setStart(e.target.value)} className="rounded-[8px] border border-border px-1.5 py-1 text-[12px]" />
        <input aria-label="Ends" type="datetime-local" value={end} onChange={(e) => setEnd(e.target.value)} className="rounded-[8px] border border-border px-1.5 py-1 text-[12px]" />
      </div>
      <input aria-label="Location" value={location} maxLength={200} placeholder="Location (optional)" onChange={(e) => setLocation(e.target.value)} className="w-full rounded-[8px] border border-border px-2 py-1 text-[12px]" />
      <div className="flex gap-1.5">
        <Button type="submit" variant="primary" className="py-1 text-[12px]">
          Save
        </Button>
        <Button className="py-1 text-[12px]" onClick={onCancel}>
          Cancel
        </Button>
      </div>
      {error && (
        <p role="alert" className="text-[12px] text-critical">
          {errorMessage(error)}
        </p>
      )}
    </form>
  );
}
