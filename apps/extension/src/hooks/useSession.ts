import { useCallback, useEffect, useState } from "react";

import type { UserView } from "../shared/messages";
import { RuntimeError } from "../services/runtime";

export interface SessionApi {
  getSession: () => Promise<UserView | null>;
  connectGoogle: () => Promise<UserView>;
  signOut: () => Promise<void>;
}

export type SessionState =
  | { status: "loading" }
  | { status: "signed_out"; error?: string }
  | { status: "connecting" }
  | { status: "signed_in"; user: UserView };

export function useSession(api: SessionApi) {
  const [state, setState] = useState<SessionState>({ status: "loading" });

  useEffect(() => {
    let cancelled = false;
    api
      .getSession()
      .then((user) => !cancelled && setState(user ? { status: "signed_in", user } : { status: "signed_out" }))
      .catch(() => !cancelled && setState({ status: "signed_out" }));
    return () => {
      cancelled = true;
    };
  }, [api]);

  const connect = useCallback(async () => {
    setState({ status: "connecting" });
    try {
      setState({ status: "signed_in", user: await api.connectGoogle() });
    } catch (error) {
      setState({ status: "signed_out", error: error instanceof RuntimeError ? error.code : "internal_error" });
    }
  }, [api]);

  const signOut = useCallback(async () => {
    try {
      await api.signOut();
    } finally {
      setState({ status: "signed_out" });
    }
  }, [api]);

  /** Called when any request reports the session is gone. */
  const expire = useCallback(() => setState({ status: "signed_out", error: "signed_out" }), []);

  return { state, connect, signOut, expire };
}
