import { useCallback, useEffect, useState } from "react";

import { RuntimeError } from "../services/runtime";

export type LoadState<T> =
  | { status: "loading" }
  | { status: "ready"; data: T }
  | { status: "error"; code: string };

/**
 * Load data from the worker; reload on demand, when `load` changes (wrap it in useCallback) or
 * when `deps` change. A `signed_out` error
 * calls `onSignedOut` (the session ended) instead of showing an error.
 */
export function useLoad<T>(load: () => Promise<T>, onSignedOut: () => void, deps: readonly unknown[] = []) {
  const [state, setState] = useState<LoadState<T>>({ status: "loading" });
  const [tick, setTick] = useState(0);

  useEffect(() => {
    let cancelled = false;
    load().then(
      (data) => !cancelled && setState({ status: "ready", data }),
      (e: unknown) => {
        if (cancelled) return;
        const code = e instanceof RuntimeError ? e.code : "internal_error";
        if (code === "signed_out") onSignedOut();
        else setState({ status: "error", code });
      },
    );
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [load, tick, onSignedOut, ...deps]);

  const reload = useCallback(() => setTick((t) => t + 1), []);
  const set = useCallback((data: T) => setState({ status: "ready", data }), []);
  return { state, reload, set };
}

export function codeOf(e: unknown): string {
  return e instanceof RuntimeError ? e.code : "internal_error";
}
