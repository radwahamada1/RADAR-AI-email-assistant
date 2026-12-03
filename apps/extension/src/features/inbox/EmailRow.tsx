import { Paperclip, Star } from "lucide-react";

import { Flag, LabelChip, PriorityBadge } from "../../components/ui/Bits";
import type { EmailSummaryView } from "../../shared/ops";
import { shortDate } from "../../utils/format";

/** One email in a list. All text is rendered as React text nodes, never as HTML. */
export function EmailRow({
  email,
  onOpen,
  selectable = false,
  selected = false,
  onToggle,
}: {
  email: EmailSummaryView;
  onOpen: (id: string) => void;
  selectable?: boolean;
  selected?: boolean;
  onToggle?: (id: string) => void;
}) {
  const sender = email.from_name || email.from_address || "Unknown sender";
  const starred = email.labels.includes("STARRED");
  const gmailImportant = email.labels.includes("IMPORTANT");
  return (
    <li className={`flex items-start gap-1 rounded-[10px] ${selected ? "bg-signal-soft/60" : ""}`}>
      {selectable && (
        <label className="flex shrink-0 cursor-pointer items-center px-1 pt-3">
          <span className="sr-only">Select email from {sender}</span>
          <input type="checkbox" checked={selected} onChange={() => onToggle?.(email.id)} className="h-4 w-4 cursor-pointer" />
        </label>
      )}
      <button
        type="button"
        onClick={() => onOpen(email.id)}
        className="block min-w-0 flex-1 rounded-[10px] px-1.5 py-2.5 text-left hover:bg-surface"
        aria-label={`${sender}: ${email.subject || "(no subject)"}`}
      >
        <div className="flex items-baseline justify-between gap-2">
          <p className={`flex min-w-0 items-center gap-1.5 text-fg ${email.is_unread ? "font-semibold" : ""}`}>
            {email.is_unread && <span aria-label="Unread" className="h-1.5 w-1.5 shrink-0 rounded-full bg-signal" />}
            {starred && <Star aria-label="Starred" size={12} className="shrink-0 fill-star text-star" />}
            {gmailImportant && !starred && (
              <span aria-label="Marked important by Gmail" title="Important" className="shrink-0 text-[11px] leading-none text-important">
                ❯
              </span>
            )}
            <span className="truncate">{sender}</span>
          </p>
          <span className="flex shrink-0 items-center gap-1.5">
            <PriorityBadge level={email.priority_level === "low" ? null : email.priority_level} />
            <time dateTime={email.internal_date} className="text-[11px] text-muted tabular-nums">
              {shortDate(email.internal_date)}
            </time>
          </span>
        </div>
        <p className={`truncate ${email.is_unread ? "font-medium text-fg" : "text-muted"}`}>
          {email.subject || "(no subject)"}
          {email.has_attachments && <Paperclip aria-label="Has attachments" size={12} className="ml-1 inline" />}
        </p>
        <p className="line-clamp-2 text-[12px] text-muted">{email.summary ?? email.snippet}</p>
        {(email.categories.length > 0 || email.action_required || email.urgent) && (
          <div className="mt-1 flex flex-wrap gap-1">
            {email.urgent && <Flag tone="urgent">Urgent</Flag>}
            {email.action_required && <Flag tone="action">Action needed</Flag>}
            {email.categories.map((c) => (
              <LabelChip key={c} label={c} uncertain={email.uncertain_categories.includes(c)} />
            ))}
          </div>
        )}
      </button>
    </li>
  );
}
