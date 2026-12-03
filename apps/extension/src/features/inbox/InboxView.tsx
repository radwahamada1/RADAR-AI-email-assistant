import { useCallback, useState } from "react";

import { Button } from "../../components/ui/Button";
import { Empty, ErrorState, LABEL_NAMES, Loading } from "../../components/ui/Bits";
import { codeOf, useLoad } from "../../hooks/useLoad";
import type { ViewProps } from "../../sidepanel/api";
import { LABELS, type EmailSummaryView, type GmailCategory, type OpInput } from "../../shared/ops";
import { errorMessage } from "../../utils/format";
import { BulkBar } from "./BulkBar";
import { EmailRow } from "./EmailRow";

export type Filter =
  | "all"
  | "important"
  | "urgent"
  | "action"
  | "unread"
  | `gmail:${GmailCategory}`
  | (typeof LABELS)[number];

type Query = OpInput<"emails">["query"];
export type BulkFilter = NonNullable<OpInput<"bulkEmails">["body"]["filter"]>;

/** The same filter object drives the list and "select all matching" bulk actions. */
export function filterQuery(filter: Filter): BulkFilter {
  if (filter === "important") return { important: true };
  if (filter === "urgent") return { urgent: true };
  if (filter === "action") return { action_required: true };
  if (filter === "unread") return { unread: true };
  if (filter.startsWith("gmail:")) return { gmail_category: filter.slice(6) as GmailCategory };
  if (filter !== "all") return { category: filter as (typeof LABELS)[number] };
  return {};
}

function query(filter: Filter, cursor?: string): Query {
  return { limit: 25, ...(cursor ? { cursor } : {}), ...filterQuery(filter) };
}

const GMAIL_TABS: { id: GmailCategory; name: string }[] = [
  { id: "primary", name: "Primary" },
  { id: "promotions", name: "Promotions" },
  { id: "social", name: "Social" },
  { id: "updates", name: "Updates" },
  { id: "forums", name: "Forums" },
];

/** Smart Inbox: classified, prioritized email with filters and bulk selection. */
export function InboxView({
  op,
  onSignedOut,
  onOpen,
  refreshKey,
  canManage = false,
  onNeedsPermission,
}: ViewProps & {
  onOpen: (id: string) => void;
  refreshKey: number;
  canManage?: boolean;
  onNeedsPermission?: (() => void) | undefined;
}) {
  const [filter, setFilter] = useState<Filter>("all");
  const [more, setMore] = useState<{ items: EmailSummaryView[]; cursor: string | null } | null>(null);
  const [moreError, setMoreError] = useState<string | null>(null);
  // The selection belongs to one filter + refresh: changing either starts with nothing selected.
  const selectionKey = `${filter}:${refreshKey}`;
  const [selection, setSelection] = useState<{ key: string; ids: Set<string>; all: boolean }>({
    key: selectionKey,
    ids: new Set(),
    all: false,
  });
  const current = selection.key === selectionKey ? selection : { key: selectionKey, ids: new Set<string>(), all: false };
  const selected = current.ids;
  const allMatching = current.all; // beyond the loaded pages
  const setSelected = (ids: Set<string>, all = false) => setSelection({ key: selectionKey, ids, all });
  const load = useCallback(async () => {
    setMore(null);
    return op("emails", { query: query(filter) });
  }, [op, filter]);
  const { state, reload } = useLoad(load, onSignedOut, [filter, refreshKey]);

  const items = state.status === "ready" ? [...state.data.items, ...(more?.items ?? [])] : [];
  const cursor = more ? more.cursor : state.status === "ready" ? state.data.next_cursor : null;

  const loadMore = async () => {
    if (!cursor) return;
    try {
      const page = await op("emails", { query: query(filter, cursor) });
      setMore((prev) => ({ items: [...(prev?.items ?? []), ...page.items], cursor: page.next_cursor }));
    } catch (e) {
      if (codeOf(e) === "signed_out") onSignedOut();
      else setMoreError(codeOf(e));
    }
  };

  const toggle = (id: string) => {
    const next = new Set(selected);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    setSelected(next);
  };
  const allLoadedSelected = items.length > 0 && items.every((e) => selected.has(e.id));
  const clear = () => setSelected(new Set());

  return (
    <section aria-labelledby="inbox-title" className="space-y-3">
      <div className="flex items-center justify-between gap-2">
        <h1 id="inbox-title" className="text-[18px] font-medium">
          Inbox
        </h1>
        <label className="sr-only" htmlFor="inbox-filter">
          Filter
        </label>
        <select
          id="inbox-filter"
          value={filter}
          onChange={(e) => setFilter(e.target.value as Filter)}
          className="rounded-full border border-border bg-bg px-3 py-1 text-[12px]"
        >
          <option value="all">All email</option>
          <optgroup label="Priority">
            <option value="important">Important</option>
            <option value="urgent">Urgent</option>
            <option value="action">Needs action</option>
            <option value="unread">Unread</option>
          </optgroup>
          <optgroup label="Gmail tabs">
            {GMAIL_TABS.map((t) => (
              <option key={t.id} value={`gmail:${t.id}`}>
                {t.name}
              </option>
            ))}
          </optgroup>
          <optgroup label="RADAR categories">
            {LABELS.map((l) => (
              <option key={l} value={l}>
                {LABEL_NAMES[l]}
              </option>
            ))}
          </optgroup>
        </select>
      </div>

      {items.length > 0 && (
        <BulkBar
          op={op}
          onSignedOut={onSignedOut}
          loadedCount={items.length}
          selectedIds={[...selected]}
          allLoadedSelected={allLoadedSelected}
          allMatching={allMatching}
          hasMore={Boolean(cursor)}
          filter={filterQuery(filter)}
          canManage={canManage}
          onToggleAll={() => setSelected(allLoadedSelected ? new Set() : new Set(items.map((e) => e.id)))}
          onSelectAllMatching={() => setSelected(new Set(items.map((e) => e.id)), true)}
          onClear={clear}
          onDone={() => {
            clear();
            reload();
          }}
          onNeedsPermission={onNeedsPermission}
        />
      )}

      {state.status === "loading" && <Loading what="email" />}
      {state.status === "error" && <ErrorState code={state.code} onRetry={reload} />}
      {state.status === "ready" && items.length === 0 && (
        <Empty>{filter === "all" ? "No email synced yet. New messages appear here after the first sync." : "Nothing matches this filter."}</Empty>
      )}
      {items.length > 0 && (
        <ul aria-label="Email" className="space-y-0.5">
          {items.map((email) => (
            <EmailRow key={email.id} email={email} onOpen={onOpen} selectable selected={selected.has(email.id)} onToggle={toggle} />
          ))}
        </ul>
      )}
      {cursor && (
        <Button className="w-full" onClick={() => void loadMore()}>
          Load more
        </Button>
      )}
      {moreError && (
        <p role="alert" className="text-[12px] text-critical">
          {errorMessage(moreError)}
        </p>
      )}
    </section>
  );
}
