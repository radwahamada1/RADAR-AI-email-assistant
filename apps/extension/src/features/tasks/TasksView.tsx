import { Plus } from "lucide-react";
import { useCallback, useState, type FormEvent } from "react";

import { Button } from "../../components/ui/Button";
import { Empty, ErrorState, Loading, SectionTitle } from "../../components/ui/Bits";
import { codeOf, useLoad } from "../../hooks/useLoad";
import type { ViewProps } from "../../sidepanel/api";
import type { TaskView } from "../../shared/ops";
import { errorMessage, isOverdue } from "../../utils/format";
import { TaskItem } from "./TaskItem";

export function TasksView({ op, onSignedOut, onOpenEmail }: ViewProps & { onOpenEmail: (id: string) => void }) {
  const [showDone, setShowDone] = useState(false);
  const load = useCallback(() => op("tasks", { query: { include_closed: showDone } }), [op, showDone]);
  const { state, reload, set } = useLoad(load, onSignedOut, [showDone]);
  const [title, setTitle] = useState("");
  const [due, setDue] = useState("");
  const [error, setError] = useState<string | null>(null);

  if (state.status === "loading") return <Loading what="tasks" />;
  if (state.status === "error") return <ErrorState code={state.code} onRetry={reload} />;
  const items = state.data.items.filter((t) => showDone || (t.status !== "done" && t.status !== "dismissed"));
  const replace = (task: TaskView) => set({ items: state.data.items.map((t) => (t.id === task.id ? task : t)) });
  const drop = (id: string) => set({ items: state.data.items.filter((t) => t.id !== id) });

  const add = async (ev: FormEvent) => {
    ev.preventDefault();
    if (!title.trim()) return;
    setError(null);
    try {
      const task = await op("createTask", {
        body: { title: title.trim(), due_at: due ? new Date(due).toISOString() : null },
      });
      set({ items: [task, ...state.data.items] });
      setTitle("");
      setDue("");
    } catch (e) {
      setError(codeOf(e));
    }
  };

  const overdue = items.filter((t) => isOverdue(t.due_at, t.due_precision) && t.status !== "done");
  const suggested = items.filter((t) => t.status === "suggested" && !overdue.includes(t));
  const rest = items.filter((t) => !overdue.includes(t) && !suggested.includes(t));
  const group = (name: string, list: TaskView[]) =>
    list.length > 0 && (
      <div className="space-y-2">
        <SectionTitle count={list.length}>{name}</SectionTitle>
        <ul className="space-y-1.5">
          {list.map((t) => (
            <TaskItem key={t.id} task={t} op={op} onChanged={replace} onDeleted={drop} onOpenEmail={onOpenEmail} />
          ))}
        </ul>
      </div>
    );

  return (
    <section aria-labelledby="tasks-title" className="space-y-4">
      <div className="flex items-center justify-between">
        <h1 id="tasks-title" className="text-[18px] font-semibold">
          Tasks
        </h1>
        <label className="flex items-center gap-1.5 text-[12px] text-muted">
          <input type="checkbox" checked={showDone} onChange={(e) => setShowDone(e.target.checked)} />
          Show completed
        </label>
      </div>
      <form onSubmit={(e) => void add(e)} className="flex flex-wrap gap-1.5" aria-label="Add a task">
        <input
          aria-label="New task"
          placeholder="Add a task…"
          value={title}
          maxLength={200}
          onChange={(e) => setTitle(e.target.value)}
          className="min-w-0 flex-1 rounded-[var(--radius-control)] border border-border bg-bg px-2 py-1.5"
        />
        <input
          aria-label="Due"
          type="datetime-local"
          value={due}
          onChange={(e) => setDue(e.target.value)}
          className="rounded-[var(--radius-control)] border border-border bg-bg px-2 py-1 text-[12px]"
        />
        <Button type="submit" variant="primary" icon={<Plus aria-hidden size={14} />}>
          Add
        </Button>
      </form>
      {error && <p role="alert" className="text-[12px] text-critical">{errorMessage(error)}</p>}
      {items.length === 0 ? (
        <Empty>
          No open tasks. RADAR adds deadlines and requests it finds in your email here — confident ones automatically,
          uncertain ones as suggestions for you to confirm.
        </Empty>
      ) : (
        <>
          {group("Overdue", overdue)}
          {group("Suggested by RADAR", suggested)}
          {group(showDone ? "All tasks" : "To do", rest)}
        </>
      )}
    </section>
  );
}
