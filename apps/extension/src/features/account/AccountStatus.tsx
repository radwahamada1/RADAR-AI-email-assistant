import { AlertTriangle, CheckCircle2, Loader2, RefreshCw } from "lucide-react";
import { useState } from "react";

import { Button } from "../../components/ui/Button";
import { isSyncing } from "../../hooks/useAccounts";
import type { AccountView } from "../../shared/messages";
import { relativeTime } from "../../utils/format";

function statusLine(account: AccountView): { icon: React.ReactNode; text: string; tone: string } {
  if (account.status === "reauth_required") {
    return { icon: <AlertTriangle aria-hidden size={14} />, text: "Google access expired. Reconnect to resume.", tone: "text-high" };
  }
  if (isSyncing(account)) {
    const what = account.sync_state === "idle" ? "Checking for new email" : "Syncing your inbox";
    return { icon: <Loader2 aria-hidden size={14} className="animate-spin" />, text: `${what}… ${account.email_count} emails`, tone: "text-muted" };
  }
  if (account.sync_state === "error") {
    return { icon: <AlertTriangle aria-hidden size={14} />, text: "Sync failed. Try again.", tone: "text-critical" };
  }
  return {
    icon: <CheckCircle2 aria-hidden size={14} />,
    text: `Up to date · ${account.email_count} emails · synced ${relativeTime(account.last_synced_at)}`,
    tone: "text-muted",
  };
}

export function AccountStatus({
  account,
  onSync,
  onReconnect,
}: {
  account: AccountView;
  onSync: () => Promise<void>;
  onReconnect: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const line = statusLine(account);
  const sync = async () => {
    setBusy(true);
    try {
      await onSync();
    } finally {
      setBusy(false);
    }
  };
  return (
    <section aria-label="Connected account" className="rounded-[var(--radius-card)] border border-border p-3">
      <div className="flex items-center justify-between gap-2">
        <div className="min-w-0">
          <p className="truncate font-medium">{account.email}</p>
          <p role="status" className={`mt-0.5 flex items-center gap-1.5 text-[12px] ${line.tone}`}>
            {line.icon}
            {line.text}
          </p>
        </div>
        {account.status === "reauth_required" ? (
          <Button variant="primary" onClick={onReconnect}>
            Reconnect
          </Button>
        ) : (
          <Button
            variant="ghost"
            aria-label="Sync now"
            title="Sync now"
            onClick={() => void sync()}
            disabled={busy || isSyncing(account)}
            icon={<RefreshCw aria-hidden size={15} className={busy ? "animate-spin" : ""} />}
          />
        )}
      </div>
    </section>
  );
}
