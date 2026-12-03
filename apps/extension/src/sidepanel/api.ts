import * as runtime from "../services/runtime";
import type { AccountView, BackendStatus, EmailView, UserView } from "../shared/messages";
import type { OpInput, OpName, OpOutput } from "../shared/ops";

export type OpFn = <K extends OpName>(name: K, input: OpInput<K>) => Promise<OpOutput<K>>;

/** Everything the side panel needs from the service worker; injectable for tests. */
export interface RadarApi {
  getBackendStatus: () => Promise<BackendStatus>;
  getSession: () => Promise<UserView | null>;
  connectGoogle: (scopeProfile?: "base" | "assistant" | "manage") => Promise<UserView>;
  signOut: () => Promise<void>;
  getAccounts: () => Promise<AccountView[]>;
  syncNow: () => Promise<void>;
  disconnectAccount: (accountId: string) => Promise<void>;
  listEmails: (cursor: string | undefined) => Promise<{ items: EmailView[]; nextCursor: string | null }>;
  op: OpFn;
}

export const defaultApi: RadarApi = {
  getBackendStatus: () => runtime.getBackendStatus(),
  getSession: () => runtime.getSession(),
  connectGoogle: (profile) => runtime.connectGoogle(profile ?? "base"),
  signOut: () => runtime.signOut(),
  getAccounts: () => runtime.getAccounts(),
  syncNow: () => runtime.syncNow(),
  disconnectAccount: (id) => runtime.disconnectAccount(id),
  listEmails: (cursor) => runtime.listEmails(cursor),
  op: (name, input) => runtime.op(name, input),
};

export interface ViewProps {
  op: OpFn;
  onSignedOut: () => void;
}
