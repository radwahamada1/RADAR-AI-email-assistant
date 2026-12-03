import { Bell, Check, CheckCheck, Pencil, Trash2, X } from "lucide-react";
import { useState, type FormEvent } from "react";

import { Button } from "../../components/ui/Button";
import { Flag, PriorityBadge } from "../../components/ui/Bits";
import { codeOf } from "../../hooks/useLoad";
import type { OpFn } from "../../sidepanel/api";
import { TASK_CATEGORIES, type TaskView } from "../../shared/ops";
import { dueLabel, errorMessage, isOverdue, shortDate } from "../../utils/format";

export const CATEGORY_NAMES: Record<string, string> = {
  registration: "Registration",
  application: "Application",
  assignment: "Assignment",
  payment: "Payment",
  document: "Documents",
  event: "Event",
  meeting: "Meeting",
  follow_up: "Follow-up",
  action: "Action",
  other: "Other",
};

/** `<input type="datetime-local">` value for an ISO timestamp, in local time. */
export function localInput(iso: string | null): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

/** A task with its deadline countdown, source email, confirmation state and actions. */
export function TaskItem({
  task,
  op,
  onChanged,
  onDeleted,
  onOpenEmail,
}: {
  task: TaskView;
  op: OpFn;
  onChanged: (task: TaskView) => void;
  onDeleted?: (id: string) => void;
  onOpenEmail?: (id: string) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [editing, setEditing] = useState(false);
  const [title, setTitle] = useState(task.title);
  const [due, setDue] = useState(localInput(task.due_at));
  const [category, setCategory] = useState(task.category);
  const overdue = isOverdue(task.due_at, task.due_precision);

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
  const update = (status: TaskView["status"]) =>
    call(async () => onChanged(await op("updateTask", { id: task.id, body: { status } })));
  const save = (ev: FormEvent) => {
    ev.preventDefault();
    void call(async () => {
      const body = {
        title: title.trim() || task.title,
        category: category as (typeof TASK_CATEGORIES)[number],
        due_at: due ? new Date(due).toISOString() : null,
      };
      onChanged(await op("updateTask", { id: task.id, body }));
      setEditing(false);
    });
  };
  const remove = () =>
    call(async () => {
      await op("deleteTask", { id: task.id });
      onDeleted?.(task.id);
    });

  const done = task.status === "done";
  const needsConfirmation = task.status === "suggested";
  return (
    <li className="rounded-[12px] border border-border bg-bg p-2.5">
      {!editing ? (
        <div className="flex items-start justify-between gap-2">
          <div className="min-w-0">
            <p className={`font-medium ${done ? "text-muted line-through" : "text-fg"}`}>{task.title}</p>
            <p className={`text-[12px] ${overdue && !done ? "font-medium text-critical" : "text-muted"}`}>
              {dueLabel(task.due_at, task.due_precision, task.due_text)}
              {needsConfirmation && <span className="ml-1.5 text-[11px] text-signal">· Suggested</span>}
            </p>
            <div className="mt-1 flex flex-wrap items-center gap-1">
              {task.category !== "other" && <Flag tone="info">{CATEGORY_NAMES[task.category] ?? task.category}</Flag>}
              {needsConfirmation && task.confidence !== null && (
                <Flag tone={task.confidence < 0.6 ? "important" : "info"}>
                  {task.confidence < 0.6 ? "Unsure — please check" : `${Math.round(task.confidence * 100)}% sure`}
                </Flag>
              )}
              {task.remind_at && !done && (
                <span className="inline-flex items-center gap-0.5 text-[11px] text-muted" title="Suggested reminder">
                  <Bell aria-hidden size={11} /> {shortDate(task.remind_at)}
                </span>
              )}
            </div>
            {task.source_email_id && onOpenEmail && (
              <button
                type="button"
                className="mt-0.5 block max-w-full truncate text-left text-[11px] text-muted hover:underline"
                onClick={() => onOpenEmail(task.source_email_id as string)}
              >
                From: {task.source_subject || "an email"}
              </button>
            )}
            {needsConfirmation && task.evidence && (
              <p className="mt-1 line-clamp-2 border-l-2 border-border pl-2 text-[11px] italic text-muted">“{task.evidence}”</p>
            )}
          </div>
          <PriorityBadge level={task.priority === "medium" || task.priority === "low" ? null : task.priority} />
        </div>
      ) : (
        <form onSubmit={save} className="space-y-1.5" aria-label={`Edit ${task.title}`}>
          <input
            aria-label="Task title"
            value={title}
            maxLength={200}
            onChange={(e) => setTitle(e.target.value)}
            className="w-full rounded-[8px] border border-border px-2 py-1"
          />
          <div className="flex flex-wrap gap-1.5">
            <input
              aria-label="Deadline"
              type="datetime-local"
              value={due}
              onChange={(e) => setDue(e.target.value)}
              className="rounded-[8px] border border-border px-2 py-1 text-[12px]"
            />
            <select
              aria-label="Category"
              value={category}
              onChange={(e) => setCategory(e.target.value)}
              className="rounded-[8px] border border-border px-2 py-1 text-[12px]"
            >
              {TASK_CATEGORIES.map((c) => (
                <option key={c} value={c}>
                  {CATEGORY_NAMES[c]}
                </option>
              ))}
            </select>
          </div>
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
      {!done && !editing && (
        <div className="mt-2 flex flex-wrap gap-1.5">
          {needsConfirmation && (
            <Button
              variant="tonal"
              className="py-1 text-[12px]"
              disabled={busy}
              icon={<CheckCheck aria-hidden size={13} />}
              onClick={() => void update("confirmed")}
            >
              Confirm
            </Button>
          )}
          <Button className="py-1 text-[12px]" disabled={busy} icon={<Check aria-hidden size={13} />} onClick={() => void update("done")}>
            Done
          </Button>
          <Button
            variant="ghost"
            className="py-1 text-[12px]"
            disabled={busy}
            icon={<Pencil aria-hidden size={13} />}
            onClick={() => setEditing(true)}
          >
            Edit
          </Button>
          <Button
            variant="ghost"
            className="py-1 text-[12px]"
            disabled={busy}
            icon={<X aria-hidden size={13} />}
            onClick={() => void update("dismissed")}
          >
            Dismiss
          </Button>
          {onDeleted && (
            <Button
              variant="ghost"
              className="py-1 text-[12px]"
              disabled={busy}
              icon={<Trash2 aria-hidden size={13} />}
              onClick={() => void remove()}
              aria-label={`Delete ${task.title}`}
            >
              Delete
            </Button>
          )}
        </div>
      )}
      {done && (
        <div className="mt-2">
          <Button variant="ghost" className="py-1 text-[12px]" disabled={busy} onClick={() => void update("confirmed")}>
            Reopen
          </Button>
        </div>
      )}
      {error && (
        <p role="alert" className="mt-1 text-[12px] text-critical">
          {errorMessage(error)}
        </p>
      )}
    </li>
  );
}
