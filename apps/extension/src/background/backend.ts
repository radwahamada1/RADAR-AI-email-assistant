/**
 * Backend client used ONLY by the service worker.
 *
 * The service worker is the single context that holds RADAR session tokens and talks to the
 * backend. UI pages ask for named operations via validated messages and can never make the
 * extension call an arbitrary URL.
 *
 * Safeguards: fixed origin (build-time), allowlisted routes with typed path parameters, no
 * cookies, no redirects, timeout, response size cap, and schema validation of every response.
 */
import { z } from "zod";

import type { BackendStatus } from "../shared/messages";

declare const __RADAR_API_ORIGIN__: string;

export const API_ORIGIN: string = typeof __RADAR_API_ORIGIN__ === "string" ? __RADAR_API_ORIGIN__ : "";

const MAX_RESPONSE_BYTES = 512 * 1024;
const DEFAULT_TIMEOUT_MS = 10_000;
const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;

/** The only backend endpoints the extension may call. */
export const ROUTES = {
  healthReady: { method: "GET", path: "/api/v1/health/ready", auth: false },
  authStart: { method: "POST", path: "/api/v1/auth/google/start", auth: false },
  authCallback: { method: "POST", path: "/api/v1/auth/google/callback", auth: false },
  authRefresh: { method: "POST", path: "/api/v1/auth/refresh", auth: false },
  authLogout: { method: "POST", path: "/api/v1/auth/logout", auth: true },
  me: { method: "GET", path: "/api/v1/me", auth: true },
  accounts: { method: "GET", path: "/api/v1/accounts", auth: true },
  accountDelete: { method: "DELETE", path: "/api/v1/accounts/:id", auth: true },
  sync: { method: "POST", path: "/api/v1/sync", auth: true },
  emails: { method: "GET", path: "/api/v1/emails", auth: true },
  emailDetail: { method: "GET", path: "/api/v1/emails/:id", auth: true },
  emailLabels: { method: "POST", path: "/api/v1/emails/:id/labels", auth: true },
  emailAnalyze: { method: "POST", path: "/api/v1/emails/:id/analyze", auth: true },
  dashboard: { method: "GET", path: "/api/v1/dashboard", auth: true },
  capabilities: { method: "GET", path: "/api/v1/capabilities", auth: true },
  tasks: { method: "GET", path: "/api/v1/tasks", auth: true },
  taskCreate: { method: "POST", path: "/api/v1/tasks", auth: true },
  taskUpdate: { method: "PATCH", path: "/api/v1/tasks/:id", auth: true },
  jobs: { method: "GET", path: "/api/v1/jobs", auth: true },
  jobUpdate: { method: "PATCH", path: "/api/v1/jobs/:id", auth: true },
  preferences: { method: "GET", path: "/api/v1/preferences", auth: true },
  preferencesUpdate: { method: "PATCH", path: "/api/v1/preferences", auth: true },
  senderRules: { method: "GET", path: "/api/v1/sender-rules", auth: true },
  senderRuleCreate: { method: "POST", path: "/api/v1/sender-rules", auth: true },
  senderRuleDelete: { method: "DELETE", path: "/api/v1/sender-rules/:id", auth: true },
  assistantMessage: { method: "POST", path: "/api/v1/assistant/messages", auth: true },
  conversations: { method: "GET", path: "/api/v1/assistant/conversations", auth: true },
  conversation: { method: "GET", path: "/api/v1/assistant/conversations/:id", auth: true },
  conversationDelete: { method: "DELETE", path: "/api/v1/assistant/conversations/:id", auth: true },
  actions: { method: "GET", path: "/api/v1/actions", auth: true },
  actionApprove: { method: "POST", path: "/api/v1/actions/:id/approve", auth: true },
  actionReject: { method: "POST", path: "/api/v1/actions/:id/reject", auth: true },
  notifications: { method: "GET", path: "/api/v1/notifications", auth: true },
  notificationsAck: { method: "POST", path: "/api/v1/notifications/ack", auth: true },
  // --- upgrade: notification center, calendar, inbox actions, cleanup ---
  notificationCenter: { method: "GET", path: "/api/v1/notifications/center", auth: true },
  notificationsUnread: { method: "GET", path: "/api/v1/notifications/unread-count", auth: true },
  notificationsRead: { method: "POST", path: "/api/v1/notifications/read", auth: true },
  notificationsDismiss: { method: "POST", path: "/api/v1/notifications/dismiss", auth: true },
  taskDelete: { method: "DELETE", path: "/api/v1/tasks/:id", auth: true },
  calendar: { method: "GET", path: "/api/v1/calendar", auth: true },
  calendarCreate: { method: "POST", path: "/api/v1/calendar", auth: true },
  calendarUpdate: { method: "PATCH", path: "/api/v1/calendar/:id", auth: true },
  calendarDelete: { method: "DELETE", path: "/api/v1/calendar/:id", auth: true },
  calendarToGoogle: { method: "POST", path: "/api/v1/calendar/:id/google", auth: true },
  emailsBulk: { method: "POST", path: "/api/v1/emails/bulk", auth: true },
  cleanupPreview: { method: "GET", path: "/api/v1/cleanup/preview", auth: true },
  cleanupRun: { method: "POST", path: "/api/v1/cleanup/run", auth: true },
  cleanupRuns: { method: "GET", path: "/api/v1/cleanup/runs", auth: true },
  cleanupUndo: { method: "POST", path: "/api/v1/cleanup/runs/:id/undo", auth: true },
} as const;

export type RouteName = keyof typeof ROUTES;

export class BackendError extends Error {
  constructor(
    readonly code: "network" | "timeout" | "too_large" | "invalid_response" | "http" | "invalid_request",
    readonly status?: number,
    readonly problemCode?: string,
  ) {
    super(problemCode ?? code);
  }
}

export interface CallOptions {
  params?: Record<string, string>;
  query?: Record<string, string | number | boolean | readonly string[] | undefined>;
  body?: unknown;
  token?: string;
  fetchImpl?: typeof fetch;
  timeoutMs?: number;
}

export interface BackendResponse {
  status: number;
  body: unknown;
}

export function buildUrl(route: RouteName, options: Pick<CallOptions, "params" | "query"> = {}): string {
  const path = ROUTES[route].path.replace(/:([a-z]+)/g, (_, name: string) => {
    const value = options.params?.[name];
    if (!value || !UUID_RE.test(value)) throw new BackendError("invalid_request");
    return value;
  });
  const url = new URL(path, API_ORIGIN);
  for (const [key, value] of Object.entries(options.query ?? {})) {
    if (value === undefined) continue;
    if (Array.isArray(value)) for (const item of value) url.searchParams.append(key, String(item));
    else url.searchParams.set(key, String(value));
  }
  return url.toString();
}

export async function callBackend(route: RouteName, options: CallOptions = {}): Promise<BackendResponse> {
  const { method } = ROUTES[route];
  const url = buildUrl(route, options);
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), options.timeoutMs ?? DEFAULT_TIMEOUT_MS);
  const headers: Record<string, string> = { Accept: "application/json" };
  if (options.token) headers.Authorization = `Bearer ${options.token}`;
  if (options.body !== undefined) headers["Content-Type"] = "application/json";
  let response: Response;
  try {
    response = await (options.fetchImpl ?? fetch)(url, {
      method,
      signal: controller.signal,
      credentials: "omit",
      cache: "no-store",
      redirect: "error", // never follow the backend somewhere else
      headers,
      ...(options.body !== undefined ? { body: JSON.stringify(options.body) } : {}),
    });
  } catch {
    throw new BackendError(controller.signal.aborted ? "timeout" : "network");
  } finally {
    clearTimeout(timer);
  }

  const declared = Number(response.headers.get("content-length") ?? "0");
  if (declared > MAX_RESPONSE_BYTES) throw new BackendError("too_large", response.status);
  const text = await response.text();
  if (text.length > MAX_RESPONSE_BYTES) throw new BackendError("too_large", response.status);
  let body: unknown = null;
  if (text) {
    try {
      body = JSON.parse(text);
    } catch {
      throw new BackendError("invalid_response", response.status);
    }
  }
  return { status: response.status, body };
}

const problemSchema = z.object({ code: z.string().max(64) }).passthrough();

/** Throw a BackendError for non-2xx responses, carrying the backend's problem `code`. */
export function ensureOk(response: BackendResponse): BackendResponse {
  if (response.status >= 200 && response.status < 300) return response;
  const problem = problemSchema.safeParse(response.body);
  throw new BackendError("http", response.status, problem.success ? problem.data.code : undefined);
}

export function parseBody<T>(schema: z.ZodType<T>, response: BackendResponse): T {
  const parsed = schema.safeParse(response.body);
  if (!parsed.success) throw new BackendError("invalid_response", response.status);
  return parsed.data;
}

// --- response schemas ---------------------------------------------------------------------

export const userSchema = z.object({
  id: z.string().regex(UUID_RE),
  email: z.string().max(320),
  display_name: z.string().max(500).nullable(),
});

export const tokenResponseSchema = z.object({
  access_token: z.string().startsWith("rdr_at_").max(256),
  refresh_token: z.string().startsWith("rdr_rt_").max(256),
  token_type: z.literal("bearer"),
  expires_in: z.number().int().positive().max(86_400),
  user: userSchema,
});

export const startResponseSchema = z.object({
  authorization_url: z.string().url().max(4096),
  state: z.string().min(16).max(256),
});

export const accountSchema = z.object({
  id: z.string().regex(UUID_RE),
  email: z.string().max(320),
  status: z.enum(["active", "reauth_required", "disconnected"]),
  sync_state: z.enum(["pending", "initial_sync", "idle", "error"]),
  initial_sync_completed_at: z.string().nullable(),
  last_synced_at: z.string().nullable(),
  last_sync_error: z.string().max(1000).nullable(),
  email_count: z.number().int().nonnegative(),
  pending_jobs: z.number().int().nonnegative(),
  scopes: z.array(z.string().max(200)).max(50),
});
export const accountListSchema = z.object({ accounts: z.array(accountSchema).max(20) });

export const emailSummarySchema = z.object({
  id: z.string().regex(UUID_RE),
  thread_id: z.string().regex(UUID_RE),
  from_name: z.string().max(2000).nullable(),
  from_address: z.string().max(320).nullable(),
  subject: z.string().max(2000).nullable(),
  snippet: z.string().max(1000).nullable(),
  internal_date: z.string().max(64),
  is_unread: z.boolean(),
  labels: z.array(z.string().max(200)).max(200),
  has_attachments: z.boolean(),
});
export const emailPageSchema = z.object({
  items: z.array(emailSummarySchema).max(100),
  next_cursor: z.string().max(200).nullable(),
});

export type Account = z.infer<typeof accountSchema>;
export type EmailSummary = z.infer<typeof emailSummarySchema>;
export type User = z.infer<typeof userSchema>;

const readinessSchema = z.object({
  status: z.enum(["ready", "not_ready"]),
  checks: z.record(z.string(), z.boolean()),
});

export async function getBackendStatus(fetchImpl: typeof fetch = fetch): Promise<BackendStatus> {
  try {
    const { status, body } = await callBackend("healthReady", { fetchImpl, timeoutMs: 5000 });
    if (status !== 200 && status !== 503) return "offline";
    const parsed = readinessSchema.safeParse(body);
    if (!parsed.success) return "offline";
    return status === 200 && parsed.data.status === "ready" ? "ready" : "not_ready";
  } catch {
    return "offline";
  }
}
