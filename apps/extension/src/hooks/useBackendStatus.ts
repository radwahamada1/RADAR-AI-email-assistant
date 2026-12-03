import { useEffect, useState } from "react";

import type { BackendStatus } from "../shared/messages";

export type StatusState = BackendStatus | "checking";

/** Checks backend readiness on mount and every `intervalMs` while the panel is open. */
export function useBackendStatus(check: () => Promise<BackendStatus>, intervalMs = 30_000): StatusState {
  const [status, setStatus] = useState<StatusState>("checking");

  useEffect(() => {
    let cancelled = false;
    const run = async () => {
      const next = await check();
      if (!cancelled) setStatus(next);
    };
    void run();
    const timer = setInterval(() => void run(), intervalMs);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, [check, intervalMs]);

  return status;
}
