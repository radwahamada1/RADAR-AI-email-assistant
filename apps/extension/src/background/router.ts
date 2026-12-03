/** Maps validated messages to handlers. Kept separate from chrome.* wiring so it is unit-testable. */
import type { MessageType, RadarMessage, ResponseFor } from "../shared/messages";
import type { ApiDeps } from "./api";
import * as api from "./api";
import { ConnectError, connectGoogle } from "./auth";
import { BackendError, getBackendStatus } from "./backend";
import { BADGE_OPS, refreshBadge } from "./badge";
import { getUser } from "./session";

export interface RouterDeps {
  version: string;
  getBackendStatus: typeof getBackendStatus;
  connectGoogle: typeof connectGoogle;
  api: Pick<typeof api, "listAccounts" | "listEmails" | "requestSync" | "disconnectAccount" | "signOut" | "runOp">;
  getUser: typeof getUser;
  apiDeps?: ApiDeps;
  /** Recompute the toolbar badge (fire-and-forget after state-changing operations). */
  refreshBadge?: () => Promise<unknown>;
}

export const defaultDeps = (version: string): RouterDeps => ({
  version,
  getBackendStatus,
  connectGoogle,
  api,
  getUser,
  refreshBadge: () => refreshBadge(),
});

/** Map any failure to a short, stable error code; never leak raw messages to the UI. */
export function errorCode(error: unknown): string {
  if (error instanceof api.SignedOutError) return "signed_out";
  if (error instanceof api.InvalidInputError) return "invalid_request";
  if (error instanceof ConnectError) return error.code;
  if (error instanceof BackendError) {
    if (error.code === "network" || error.code === "timeout") return "offline";
    if (error.problemCode && /^[a-z_]{1,48}$/.test(error.problemCode)) return error.problemCode;
    return "backend_error";
  }
  return "internal_error";
}

export async function route(message: RadarMessage, deps: RouterDeps): Promise<ResponseFor<MessageType>> {
  try {
    switch (message.type) {
      case "radar/get-status":
        return { ok: true, version: deps.version };
      case "radar/get-backend-status":
        return { ok: true, status: await deps.getBackendStatus() };
      case "radar/get-session": {
        const user = await deps.getUser();
        return { ok: true, signedIn: user !== null, user };
      }
      case "radar/connect-google": {
        const user = await deps.connectGoogle({}, message.scopeProfile ?? "base");
        void deps.refreshBadge?.().catch(() => undefined);
        return { ok: true, user };
      }
      case "radar/sign-out":
        await deps.api.signOut(deps.apiDeps);
        void deps.refreshBadge?.().catch(() => undefined); // signed out → badge cleared
        return { ok: true };
      case "radar/get-accounts":
        return { ok: true, accounts: await deps.api.listAccounts(deps.apiDeps) };
      case "radar/sync-now":
        await deps.api.requestSync(deps.apiDeps);
        return { ok: true };
      case "radar/disconnect-account":
        await deps.api.disconnectAccount(message.accountId, deps.apiDeps);
        return { ok: true };
      case "radar/list-emails": {
        const page = await deps.api.listEmails({ cursor: message.cursor, limit: message.limit }, deps.apiDeps);
        return { ok: true, items: page.items, next_cursor: page.next_cursor };
      }
      case "radar/op": {
        const data = await deps.api.runOp(message.op, message.input, deps.apiDeps);
        if (BADGE_OPS.has(message.op)) void deps.refreshBadge?.().catch(() => undefined);
        return { ok: true, data };
      }
    }
  } catch (error) {
    return { ok: false, error: errorCode(error) };
  }
}
