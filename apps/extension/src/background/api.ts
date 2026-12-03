/**
 * Authenticated backend operations (service worker only). Handles access-token refresh: on a
 * missing/expired token or a 401, refresh once (single-flight across concurrent calls) and retry.
 * If refreshing fails, the local session is cleared and callers see `signed_out`.
 */
import {
  accountListSchema,
  BackendError,
  callBackend,
  emailPageSchema,
  ensureOk,
  parseBody,
  tokenResponseSchema,
  type Account,
  type CallOptions,
  type EmailSummary,
  type RouteName,
} from "./backend";
import type { z } from "zod";

import { OPS, type OpName } from "../shared/ops";
import {
  clearSession,
  getAccessToken,
  getRefreshToken,
  saveSession,
  type StorageAreas,
} from "./session";

export class SignedOutError extends Error {
  constructor() {
    super("signed_out");
  }
}

export class InvalidInputError extends Error {
  constructor() {
    super("invalid_request");
  }
}

export interface ApiDeps {
  fetchImpl?: typeof fetch;
  areas?: StorageAreas;
}

let refreshing: Promise<string> | null = null;

/** Exposed for tests: forget any in-flight refresh. */
export function resetRefreshState(): void {
  refreshing = null;
}

async function refreshAccessToken(deps: ApiDeps): Promise<string> {
  refreshing ??= (async () => {
    try {
      const refreshToken = await getRefreshToken(deps.areas);
      if (!refreshToken) throw new SignedOutError();
      const response = await callBackend("authRefresh", {
        body: { refresh_token: refreshToken },
        ...(deps.fetchImpl ? { fetchImpl: deps.fetchImpl } : {}),
      });
      if (response.status === 401) {
        await clearSession(deps.areas);
        throw new SignedOutError();
      }
      const tokens = parseBody(tokenResponseSchema, ensureOk(response));
      await saveSession(
        { accessToken: tokens.access_token, refreshToken: tokens.refresh_token, expiresIn: tokens.expires_in, user: tokens.user },
        deps.areas,
      );
      return tokens.access_token;
    } finally {
      refreshing = null;
    }
  })();
  return refreshing;
}

export async function authorizedCall(
  route: RouteName,
  options: Omit<CallOptions, "token" | "fetchImpl"> = {},
  deps: ApiDeps = {},
) {
  const fetchOpt = deps.fetchImpl ? { fetchImpl: deps.fetchImpl } : {};
  let token = (await getAccessToken(deps.areas)) ?? (await refreshAccessToken(deps));
  let response = await callBackend(route, { ...options, ...fetchOpt, token });
  if (response.status === 401) {
    token = await refreshAccessToken(deps);
    response = await callBackend(route, { ...options, ...fetchOpt, token });
    if (response.status === 401) {
      await clearSession(deps.areas);
      throw new SignedOutError();
    }
  }
  return ensureOk(response);
}

export async function listAccounts(deps: ApiDeps = {}): Promise<Account[]> {
  return parseBody(accountListSchema, await authorizedCall("accounts", {}, deps)).accounts;
}

export async function listEmails(
  query: { cursor?: string | undefined; limit?: number | undefined },
  deps: ApiDeps = {},
): Promise<{ items: EmailSummary[]; next_cursor: string | null }> {
  return parseBody(emailPageSchema, await authorizedCall("emails", { query }, deps));
}

export async function requestSync(deps: ApiDeps = {}): Promise<void> {
  await authorizedCall("sync", {}, deps);
}

export async function disconnectAccount(accountId: string, deps: ApiDeps = {}): Promise<void> {
  await authorizedCall("accountDelete", { params: { id: accountId } }, deps);
}

export async function signOut(deps: ApiDeps = {}): Promise<void> {
  try {
    await authorizedCall("authLogout", {}, deps);
  } catch (error) {
    if (!(error instanceof SignedOutError) && !(error instanceof BackendError)) throw error;
  } finally {
    await clearSession(deps.areas);
  }
}

/**
 * Run an allowlisted operation (shared/ops.ts): validate the input, call its fixed route, and
 * validate the response. Unknown fields are rejected on input and stripped on output.
 */
export async function runOp(name: OpName, rawInput: unknown, deps: ApiDeps = {}): Promise<unknown> {
  const spec = OPS[name];
  const parsed = spec.input.safeParse(rawInput ?? {});
  if (!parsed.success) throw new InvalidInputError();
  const input = parsed.data as { id?: string; query?: Record<string, string | number | boolean | string[]>; body?: unknown };
  const options: Omit<CallOptions, "token" | "fetchImpl"> = {};
  if (input.id) options.params = { id: input.id };
  if (input.query) options.query = input.query;
  if (input.body !== undefined) options.body = input.body;
  if ("timeoutMs" in spec) options.timeoutMs = spec.timeoutMs;
  const response = await authorizedCall(spec.route as RouteName, options, deps);
  return parseBody(spec.output as z.ZodType<unknown>, response);
}
