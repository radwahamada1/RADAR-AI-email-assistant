import { useCallback, useEffect, useState } from "react";

import type { AccountView } from "../shared/messages";
import { RuntimeError } from "../services/runtime";

const ACTIVE_POLL_MS = 3000; // while a sync is running
const IDLE_POLL_MS = 30_000;

export function isSyncing(account: AccountView): boolean {
  return account.sync_state === "pending" || account.sync_state === "initial_sync" || account.pending_jobs > 0;
}

/** Loads connected accounts and polls faster while a sync is in progress. */
export function useAccounts(load: () => Promise<AccountView[]>, onSignedOut: () => void, enabled: boolean) {
  const [accounts, setAccounts] = useState<AccountView[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [generation, setGeneration] = useState(0);

  useEffect(() => {
    if (!enabled) return;
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const poll = async () => {
      let next: AccountView[] | null = null;
      try {
        next = await load();
        if (cancelled) return;
        setAccounts(next);
        setError(null);
      } catch (e) {
        if (cancelled) return;
        const code = e instanceof RuntimeError ? e.code : "internal_error";
        if (code === "signed_out") {
          onSignedOut();
          return;
        }
        setError(code);
      }
      timer = setTimeout(() => void poll(), next?.some(isSyncing) ? ACTIVE_POLL_MS : IDLE_POLL_MS);
    };
    void poll();
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [enabled, load, onSignedOut, generation]);

  /** Re-fetch now (restarts the polling cycle). */
  const refresh = useCallback(async () => setGeneration((g) => g + 1), []);

  return { accounts: enabled ? accounts : null, error, refresh };
}
