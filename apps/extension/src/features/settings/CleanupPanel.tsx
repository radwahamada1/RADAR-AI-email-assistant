import { RotateCcw, Trash2 } from "lucide-react";
import { useCallback, useState } from "react";

import { Button } from "../../components/ui/Button";
import { ErrorState, Loading } from "../../components/ui/Bits";
import { codeOf, useLoad } from "../../hooks/useLoad";
import type { ViewProps } from "../../sidepanel/api";
import type { CleanupRunView, PreferencesView } from "../../shared/ops";
import { errorMessage, scopeMessage, shortDate } from "../../utils/format";

const CATEGORIES: { id: "promotions" | "social" | "updates" | "forums"; name: string }[] = [
  { id: "promotions", name: "Promotions" },
  { id: "social", name: "Social" },
  { id: "updates", name: "Updates" },
  { id: "forums", name: "Forums" },
];

/**
 * Optional weekly cleanup (off by default). Moves old mail from the chosen Gmail tabs to Trash —
 * never starred/important mail or anything with a task, event or important information — and
 * every run can be undone while Gmail keeps it in Trash (30 days).
 */
export function CleanupPanel({
  op,
  onSignedOut,
  prefs,
  onSave,
  onNeedsPermission,
}: ViewProps & {
  prefs: PreferencesView;
  onSave: (changes: Partial<PreferencesView>) => Promise<void>;
  onNeedsPermission: () => void;
}) {
  const preview = useLoad(useCallback(() => op("cleanupPreview", {}), [op]), onSignedOut, [
    prefs.cleanup_categories.join(","),
    prefs.cleanup_older_than_days,
  ]);
  const runs = useLoad(useCallback(() => op("cleanupRuns", {}), [op]), onSignedOut);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [confirm, setConfirm] = useState(false);

  const act = async (fn: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    try {
      await fn();
    } catch (e) {
      const code = codeOf(e);
      if (code === "scope_required") onNeedsPermission();
      setError(code);
    } finally {
      setBusy(false);
    }
  };
  const runNow = () =>
    act(async () => {
      const run = await op("cleanupRun", {});
      setConfirm(false);
      if (runs.state.status === "ready") runs.set([run, ...runs.state.data]);
      preview.reload();
    });
  const undo = (run: CleanupRunView) =>
    act(async () => {
      const updated = await op("cleanupUndo", { id: run.id });
      if (runs.state.status === "ready") runs.set(runs.state.data.map((r) => (r.id === run.id ? updated : r)));
      preview.reload();
    });
  const toggleCategory = (id: (typeof CATEGORIES)[number]["id"], on: boolean) => {
    const next = on ? [...new Set([...prefs.cleanup_categories, id])] : prefs.cleanup_categories.filter((c) => c !== id);
    if (next.length > 0) void onSave({ cleanup_categories: next });
  };

  return (
    <div className="space-y-2">
      <label className="flex items-start justify-between gap-3">
        <span>
          <span className="block text-[13px] text-fg">Automatic weekly cleanup</span>
          <span className="block text-[11px] text-muted">
            Off by default. Moves old emails from the selected Gmail tabs to Trash — recoverable for 30 days, never permanently deleted.
          </span>
        </span>
        <input
          type="checkbox"
          role="switch"
          aria-label="Automatic cleanup"
          checked={prefs.cleanup_enabled}
          onChange={(e) => void onSave({ cleanup_enabled: e.target.checked })}
          className="mt-1"
        />
      </label>

      <fieldset className="space-y-1">
        <legend className="text-[12px] text-muted">Include</legend>
        <div className="flex flex-wrap gap-1.5">
          {CATEGORIES.map((c) => {
            const on = prefs.cleanup_categories.includes(c.id);
            return (
              <label
                key={c.id}
                className={`flex cursor-pointer items-center gap-1 rounded-full border px-2 py-0.5 text-[12px] ${on ? "border-signal bg-signal-soft text-ink" : "border-border"}`}
              >
                <input type="checkbox" checked={on} onChange={(e) => toggleCategory(c.id, e.target.checked)} className="h-3 w-3" />
                {c.name}
              </label>
            );
          })}
        </div>
      </fieldset>

      <div className="grid grid-cols-2 gap-2 text-[12px]">
        <label className="flex flex-col gap-0.5">
          <span className="text-muted">Older than</span>
          <select
            value={prefs.cleanup_older_than_days}
            onChange={(e) => void onSave({ cleanup_older_than_days: Number(e.target.value) })}
            className="rounded-[8px] border border-border px-1.5 py-1"
          >
            {[7, 14, 30, 60, 90, 180, 365].map((d) => (
              <option key={d} value={d}>
                {d} days
              </option>
            ))}
          </select>
        </label>
        <label className="flex flex-col gap-0.5">
          <span className="text-muted">Run every</span>
          <select
            value={prefs.cleanup_interval_days}
            onChange={(e) => void onSave({ cleanup_interval_days: Number(e.target.value) as 1 | 7 | 14 | 30 })}
            className="rounded-[8px] border border-border px-1.5 py-1"
          >
            <option value={1}>Day</option>
            <option value={7}>Week</option>
            <option value={14}>2 weeks</option>
            <option value={30}>Month</option>
          </select>
        </label>
      </div>

      <div className="rounded-[12px] bg-surface p-2">
        {preview.state.status === "loading" && <Loading what="preview" />}
        {preview.state.status === "error" && <ErrorState code={preview.state.code} onRetry={preview.reload} />}
        {preview.state.status === "ready" && (
          <>
            <p className="text-[12px] text-fg">
              <strong>{preview.state.data.candidates}</strong> email{preview.state.data.candidates === 1 ? "" : "s"} would move to Trash
              {preview.state.data.protected > 0 && (
                <span className="text-muted"> · {preview.state.data.protected} kept (starred, important, deadlines, events)</span>
              )}
            </p>
            {preview.state.data.next_run_at && prefs.cleanup_enabled && (
              <p className="text-[11px] text-muted">Next automatic run: {shortDate(preview.state.data.next_run_at)}</p>
            )}
            {!preview.state.data.can_manage_inbox && (
              <p className="mt-1 text-[11px] text-high">{scopeMessage("manage")}</p>
            )}
            {preview.state.data.sample.length > 0 && (
              <details className="mt-1">
                <summary className="cursor-pointer text-[12px] text-signal">Preview emails</summary>
                <ul className="mt-1 max-h-48 space-y-0.5 overflow-y-auto text-[11px]">
                  {preview.state.data.sample.map((s) => (
                    <li key={s.id} className="truncate">
                      <span className="text-muted">{shortDate(s.internal_date)} · {s.from_name || s.from_address}</span> — {s.subject || "(no subject)"}
                    </li>
                  ))}
                </ul>
              </details>
            )}
            {preview.state.data.candidates > 0 &&
              (confirm ? (
                <div role="alertdialog" aria-label="Confirm cleanup" className="mt-2 space-y-1.5">
                  <p className="text-[12px]">
                    Move {preview.state.data.candidates} emails to Gmail's Trash now? You can undo this below.
                  </p>
                  <div className="flex gap-1.5">
                    <Button variant="danger" className="py-1 text-[12px]" disabled={busy} icon={<Trash2 aria-hidden size={13} />} onClick={() => void runNow()}>
                      {busy ? "Cleaning…" : "Move to Trash"}
                    </Button>
                    <Button className="py-1 text-[12px]" onClick={() => setConfirm(false)}>
                      Cancel
                    </Button>
                  </div>
                </div>
              ) : (
                <Button className="mt-2 py-1 text-[12px]" disabled={busy} onClick={() => setConfirm(true)}>
                  Clean up now
                </Button>
              ))}
          </>
        )}
      </div>

      {runs.state.status === "ready" && runs.state.data.length > 0 && (
        <div className="space-y-1">
          <p className="text-[12px] text-muted">Cleanup history</p>
          <ul className="space-y-1">
            {runs.state.data.map((r) => (
              <li key={r.id} className="flex items-center justify-between gap-2 rounded-[8px] border border-border px-2 py-1 text-[12px]">
                <span>
                  {shortDate(r.started_at)} · {r.trigger === "scheduled" ? "Automatic" : "Manual"} ·{" "}
                  {r.status === "undone" ? `${r.trashed} restored` : r.status === "failed" ? "failed" : `${r.trashed} moved to Trash`}
                </span>
                {r.can_undo && (
                  <Button variant="ghost" className="px-2 py-0.5 text-[11px]" disabled={busy} icon={<RotateCcw aria-hidden size={12} />} onClick={() => void undo(r)}>
                    Undo
                  </Button>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}
      {error && (
        <p role="alert" className="text-[12px] text-critical">
          {error === "scope_required" ? scopeMessage("manage") : errorMessage(error)}
        </p>
      )}
    </div>
  );
}
