/**
 * Side panel → service worker client. UI code calls these functions; it never calls the backend
 * directly. Every response from the worker is validated against `responseSchemas`.
 */
import {
  responseSchemas,
  type AccountView,
  type BackendStatus,
  type EmailView,
  type MessageType,
  type RadarMessage,
  type ResponseFor,
  type UserView,
} from "../shared/messages";
import { OPS, type OpInput, type OpName, type OpOutput } from "../shared/ops";

const DEFAULT_TIMEOUT_MS = 15_000;
// The user may take a while on Google's consent screen (sign-in, 2FA).
const TIMEOUTS: Partial<Record<MessageType, number>> = { "radar/connect-google": 5 * 60_000 };

export class RuntimeError extends Error {
  constructor(readonly code: string) {
    super(code);
  }
}

export type SendFn = (message: RadarMessage) => Promise<unknown>;

const chromeSend: SendFn = (message) => chrome.runtime.sendMessage(message);

export async function request<T extends MessageType>(
  message: Extract<RadarMessage, { type: T }>,
  send: SendFn = chromeSend,
): Promise<ResponseFor<T>> {
  let timer: ReturnType<typeof setTimeout> | undefined;
  const timeout = new Promise<never>((_, reject) => {
    const msg = message as RadarMessage;
    const opTimeout = msg.type === "radar/op" ? opTimeoutMs(msg.op) : undefined;
    const ms = opTimeout ?? TIMEOUTS[message.type] ?? DEFAULT_TIMEOUT_MS;
    timer = setTimeout(() => reject(new RuntimeError("timeout")), ms);
  });
  try {
    const raw = await Promise.race([send(message), timeout]);
    const parsed = responseSchemas[message.type as T].safeParse(raw);
    if (!parsed.success) throw new RuntimeError("invalid_response");
    return parsed.data as ResponseFor<T>;
  } finally {
    clearTimeout(timer);
  }
}

/** Like `request`, but unwraps `{ok: true, ...}` and throws RuntimeError(code) otherwise. */
async function call<T extends MessageType>(
  message: Extract<RadarMessage, { type: T }>,
  send: SendFn,
): Promise<Extract<ResponseFor<T>, { ok: true }>> {
  const response = await request<T>(message, send);
  if (!response.ok) throw new RuntimeError(response.error);
  return response as Extract<ResponseFor<T>, { ok: true }>;
}

export async function getBackendStatus(send: SendFn = chromeSend): Promise<BackendStatus> {
  try {
    return (await call({ type: "radar/get-backend-status" }, send)).status;
  } catch {
    return "offline";
  }
}

export async function getSession(send: SendFn = chromeSend): Promise<UserView | null> {
  return (await call({ type: "radar/get-session" }, send)).user;
}

export async function connectGoogle(
  scopeProfile: "base" | "assistant" | "manage" = "base",
  send: SendFn = chromeSend,
): Promise<UserView> {
  return (await call({ type: "radar/connect-google", scopeProfile }, send)).user;
}

function opTimeoutMs(name: OpName): number | undefined {
  const spec = OPS[name];
  return "timeoutMs" in spec ? spec.timeoutMs + 5_000 : undefined; // worker deadline + margin
}

/** Run an allowlisted backend operation through the worker; the result is re-validated here. */
export async function op<K extends OpName>(name: K, input: OpInput<K>, send: SendFn = chromeSend): Promise<OpOutput<K>> {
  const { data } = await call({ type: "radar/op", op: name, input }, send);
  const parsed = OPS[name].output.safeParse(data);
  if (!parsed.success) throw new RuntimeError("invalid_response");
  return parsed.data as OpOutput<K>;
}

export async function signOut(send: SendFn = chromeSend): Promise<void> {
  await call({ type: "radar/sign-out" }, send);
}

export async function getAccounts(send: SendFn = chromeSend): Promise<AccountView[]> {
  return (await call({ type: "radar/get-accounts" }, send)).accounts;
}

export async function syncNow(send: SendFn = chromeSend): Promise<void> {
  await call({ type: "radar/sync-now" }, send);
}

export async function disconnectAccount(accountId: string, send: SendFn = chromeSend): Promise<void> {
  await call({ type: "radar/disconnect-account", accountId }, send);
}

export async function listEmails(
  cursor: string | undefined,
  send: SendFn = chromeSend,
): Promise<{ items: EmailView[]; nextCursor: string | null }> {
  const page = await call({ type: "radar/list-emails", limit: 25, ...(cursor ? { cursor } : {}) }, send);
  return { items: page.items, nextCursor: page.next_cursor };
}
