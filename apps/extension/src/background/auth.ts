/**
 * "Connect Gmail" via chrome.identity.launchWebAuthFlow (service worker only).
 *
 * 1. Ask the backend for a Google consent URL (backend creates single-use state + PKCE).
 * 2. Chrome shows Google's consent page in a popup; Google redirects to
 *    https://<extension-id>.chromiumapp.org/?code=…&state=…, which Chrome intercepts.
 * 3. Verify the redirect URL and that `state` matches what this flow started with.
 * 4. Send code + state to the backend, which exchanges the code with Google server-side.
 * The extension never handles Google tokens; it receives RADAR session tokens.
 */
import {
  BackendError,
  callBackend,
  ensureOk,
  parseBody,
  startResponseSchema,
  tokenResponseSchema,
  type User,
} from "./backend";
import { saveSession, type StorageAreas } from "./session";

export type ConnectErrorCode =
  | "cancelled"
  | "access_denied"
  | "state_mismatch"
  | "invalid_redirect"
  | "scope_required"
  | "google_error"
  | "invalid_oauth_state"
  | "google_client_misconfigured"
  | "google_not_configured"
  | "upstream_error"
  | "rate_limited"
  | "invalid_response"
  | "backend_error";

/** Backend problem codes the UI can explain; anything else stays "backend_error". */
const PASS_THROUGH: ReadonlySet<string> = new Set([
  "invalid_oauth_state",
  "google_client_misconfigured",
  "google_not_configured",
  "upstream_error",
  "rate_limited",
]);

function backendFailure(error: unknown): ConnectError {
  if (error instanceof BackendError && error.problemCode && PASS_THROUGH.has(error.problemCode)) {
    return new ConnectError(error.problemCode as ConnectErrorCode);
  }
  if (error instanceof BackendError && error.code === "invalid_response") return new ConnectError("invalid_response");
  return new ConnectError("backend_error");
}

export class ConnectError extends Error {
  constructor(readonly code: ConnectErrorCode) {
    super(code);
  }
}

export interface IdentityApi {
  getRedirectURL(path?: string): string;
  launchWebAuthFlow(details: { url: string; interactive: boolean }): Promise<string | undefined>;
}

export interface ConnectDeps {
  identity?: IdentityApi;
  fetchImpl?: typeof fetch;
  areas?: StorageAreas;
}

/** Validate the URL Chrome returned and extract the authorization code. */
export function parseRedirect(resultUrl: string, redirectUri: string, expectedState: string): string {
  let url: URL;
  try {
    url = new URL(resultUrl);
  } catch {
    throw new ConnectError("invalid_redirect");
  }
  const expected = new URL(redirectUri);
  if (url.protocol !== "https:" || url.host !== expected.host || url.pathname !== expected.pathname) {
    throw new ConnectError("invalid_redirect");
  }
  const error = url.searchParams.get("error");
  // Google reports problems on the redirect (e.g. access_denied, admin_policy_enforced).
  if (error) throw new ConnectError(error === "access_denied" ? "access_denied" : "google_error");
  const state = url.searchParams.get("state");
  if (!state || state !== expectedState) throw new ConnectError("state_mismatch");
  const code = url.searchParams.get("code");
  if (!code || code.length > 2048) throw new ConnectError("invalid_redirect");
  return code;
}

export async function connectGoogle(deps: ConnectDeps = {}, scopeProfile: "base" | "assistant" | "manage" = "base"): Promise<User> {
  const identity = deps.identity ?? chrome.identity;
  const fetchOpt = deps.fetchImpl ? { fetchImpl: deps.fetchImpl } : {};
  const redirectUri = identity.getRedirectURL(); // https://<extension-id>.chromiumapp.org/

  let started;
  try {
    started = parseBody(
      startResponseSchema,
      ensureOk(await callBackend("authStart", { ...fetchOpt, body: { redirect_uri: redirectUri, scope_profile: scopeProfile } })),
    );
  } catch (error) {
    if (error instanceof BackendError && (error.code === "network" || error.code === "timeout")) throw error; // "offline"
    throw backendFailure(error);
  }
  // Only ever open Google's own consent endpoint (or a loopback test fake in dev builds).
  const target = new URL(started.authorization_url);
  const allowedHost =
    target.protocol === "https:" && target.host === "accounts.google.com"
      ? true
      : import.meta.env.MODE !== "production" && ["127.0.0.1", "localhost"].includes(target.hostname);
  if (!allowedHost) throw new ConnectError("backend_error");

  let resultUrl: string | undefined;
  try {
    resultUrl = await identity.launchWebAuthFlow({ url: started.authorization_url, interactive: true });
  } catch {
    throw new ConnectError("cancelled"); // user closed the window, or it could not load
  }
  if (!resultUrl) throw new ConnectError("cancelled");
  const code = parseRedirect(resultUrl, redirectUri, started.state);

  const response = await callBackend("authCallback", {
    ...fetchOpt,
    body: { code, state: started.state, redirect_uri: redirectUri },
  });
  if (response.status === 403) throw new ConnectError("scope_required");
  let tokens;
  try {
    tokens = parseBody(tokenResponseSchema, ensureOk(response));
  } catch (error) {
    throw backendFailure(error);
  }
  await saveSession(
    { accessToken: tokens.access_token, refreshToken: tokens.refresh_token, expiresIn: tokens.expires_in, user: tokens.user },
    deps.areas,
  );
  return tokens.user;
}
