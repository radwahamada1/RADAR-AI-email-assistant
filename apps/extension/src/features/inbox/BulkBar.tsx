import {
  Archive,
  ArchiveRestore,
  BellOff,
  ChevronsRight,
  Mail,
  MailOpen,
  Tag,
  Trash2,
  type LucideIcon,
} from "lucide-react";
import { useState } from "react";

import { Button } from "../../components/ui/Button";
import { codeOf } from "../../hooks/useLoad";
import type { ViewProps } from "../../sidepanel/api";
import type { BulkAction } from "../../shared/ops";
import { errorMessage } from "../../utils/format";
import type { BulkFilter } from "./InboxView";

const ACTIONS: { id: BulkAction; label: string; icon: LucideIcon }[] = [
  { id: "mark_read", label: "Mark as read", icon: MailOpen },
  { id: "mark_unread", label: "Mark as unread", icon: Mail },
  { id: "mark_important", label: "Mark as important", icon: ChevronsRight },
  { id: "archive", label: "Archive", icon: Archive },
  { id: "move_to_inbox", label: "Move to Inbox", icon: ArchiveRestore },
  { id: "trash", label: "Move to Trash", icon: Trash2 },
  // Local to RADAR (no Gmail permission needed): dismisses suggested tasks/events.
  { id: "dismiss_suggestions", label: "Dismiss AI suggestions", icon: BellOff },
];

/**
 * Selection toolbar (Gmail style): select-all checkbox, counter, actions. Actions on Gmail need
 * the "manage" permission; "Move to Trash" asks for confirmation and is recoverable in Gmail.
 */
export function BulkBar({
  op,
  onSignedOut,
  loadedCount,
  selectedIds,
  allLoadedSelected,
  allMatching,
  hasMore,
  filter,
  canManage,
  onToggleAll,
  onSelectAllMatching,
  onClear,
  onDone,
  onNeedsPermission,
}: ViewProps & {
  loadedCount: number;
  selectedIds: string[];
  allLoadedSelected: boolean;
  allMatching: boolean;
  hasMore: boolean;
  filter: BulkFilter;
  canManage: boolean;
  onToggleAll: () => void;
  onSelectAllMatching: () => void;
  onClear: () => void;
  onDone: () => void;
  onNeedsPermission?: (() => void) | undefined;
}) {
  const [busy, setBusy] = useState<BulkAction | null>(null);
  const [message, setMessage] = useState<{ text: string; error?: boolean } | null>(null);
  const [confirmTrash, setConfirmTrash] = useState(false);
  const [labelName, setLabelName] = useState("");
  const count = selectedIds.length;
  const some = count > 0;

  const run = async (action: BulkAction, label?: string) => {
    setBusy(action);
    setMessage(null);
    try {
      const body = allMatching
        ? { action, filter, ...(label ? { label } : {}) }
        : { action, email_ids: selectedIds, ...(label ? { label } : {}) };
      const r = await op("bulkEmails", { body });
      const failed = r.failed ? `, ${r.failed} failed` : "";
      setMessage({ text: `Done: ${r.applied} updated${failed}.`, error: r.failed > 0 });
      setConfirmTrash(false);
      setLabelName("");
      onDone();
    } catch (e) {
      const code = codeOf(e);
      if (code === "signed_out") onSignedOut();
      else if (code === "scope_required") {
        setMessage({ text: "RADAR needs permission to change emails in Gmail.", error: true });
        onNeedsPermission?.();
      } else setMessage({ text: errorMessage(code), error: true });
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="sticky top-0 z-10 -mx-1 rounded-[12px] border border-border bg-bg px-2 py-1.5 shadow-[var(--shadow-card)]">
      <div className="flex items-center gap-2">
        <label className="flex items-center gap-2 text-[12px]">
          <input
            type="checkbox"
            aria-label={allLoadedSelected ? "Deselect all" : "Select all"}
            checked={allLoadedSelected}
            ref={(el) => {
              if (el) el.indeterminate = some && !allLoadedSelected;
            }}
            onChange={onToggleAll}
            className="h-4 w-4"
          />
          <span aria-live="polite" className="tabular-nums text-muted">
            {allMatching ? "All matching emails selected" : some ? `${count} selected` : `${loadedCount} shown`}
          </span>
        </label>
        {some && (
          <button type="button" onClick={onClear} className="ml-auto text-[12px] text-signal hover:underline">
            Clear
          </button>
        )}
      </div>
      {allLoadedSelected && hasMore && !allMatching && (
        <p className="mt-1 text-[12px] text-muted">
          All {loadedCount} shown emails are selected.{" "}
          <button type="button" onClick={onSelectAllMatching} className="font-medium text-signal hover:underline">
            Select all emails matching this filter
          </button>
        </p>
      )}
      {some && (
        <div role="toolbar" aria-label="Bulk actions" className="mt-1.5 flex flex-wrap gap-1">
          {ACTIONS.map(({ id, label, icon: Icon }) => (
            <button
              key={id}
              type="button"
              title={label}
              aria-label={label}
              disabled={busy !== null}
              onClick={() => (id === "trash" ? setConfirmTrash(true) : void run(id))}
              className="inline-flex items-center gap-1 rounded-full border border-border px-2 py-1 text-[11px] text-fg hover:bg-surface-2 disabled:opacity-50"
            >
              <Icon aria-hidden size={14} />
              <span className="hidden min-[420px]:inline">{label}</span>
            </button>
          ))}
          <form
            className="flex items-center gap-1"
            onSubmit={(e) => {
              e.preventDefault();
              if (labelName.trim()) void run("add_label", labelName.trim());
            }}
          >
            <label className="sr-only" htmlFor="bulk-label">
              Label name
            </label>
            <input
              id="bulk-label"
              value={labelName}
              onChange={(e) => setLabelName(e.target.value)}
              placeholder="Label"
              maxLength={100}
              className="w-20 rounded-full border border-border px-2 py-1 text-[11px]"
            />
            <button
              type="submit"
              aria-label="Apply label"
              title="Apply label"
              disabled={!labelName.trim() || busy !== null}
              className="rounded-full border border-border p-1 hover:bg-surface-2 disabled:opacity-50"
            >
              <Tag aria-hidden size={14} />
            </button>
            <button
              type="button"
              aria-label="Remove label"
              title="Remove label"
              disabled={!labelName.trim() || busy !== null}
              onClick={() => void run("remove_label", labelName.trim())}
              className="rounded-full border border-border px-2 py-1 text-[11px] hover:bg-surface-2 disabled:opacity-50"
            >
              −
            </button>
          </form>
        </div>
      )}
      {!canManage && some && (
        <p className="mt-1 text-[11px] text-muted">Changing emails in Gmail needs the inbox permission (Settings → Inbox actions).</p>
      )}
      {confirmTrash && (
        <div role="alertdialog" aria-label="Confirm move to Trash" className="mt-2 rounded-[10px] bg-surface p-2">
          <p className="text-[12px]">
            Move {allMatching ? "all matching emails" : `${count} email${count === 1 ? "" : "s"}`} to Gmail's Trash? You can
            restore them from Trash in Gmail for 30 days. Nothing is permanently deleted.
          </p>
          <div className="mt-2 flex gap-2">
            <Button variant="danger" disabled={busy !== null} onClick={() => void run("trash")}>
              Move to Trash
            </Button>
            <Button onClick={() => setConfirmTrash(false)}>Cancel</Button>
          </div>
        </div>
      )}
      {message && (
        <p role={message.error ? "alert" : "status"} className={`mt-1 text-[12px] ${message.error ? "text-critical" : "text-success"}`}>
          {message.text}
        </p>
      )}
    </div>
  );
}
