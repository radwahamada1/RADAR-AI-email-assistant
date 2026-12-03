/**
 * Typed, validated messages between extension contexts.
 *
 * Every message received via chrome.runtime.onMessage is untrusted until it passes
 * `validateIncoming`: the sender must be this extension, the message type must be on the
 * allowlist, the payload must match its schema, and the sending context must be allowed to send
 * that type (e.g. only extension pages may ask for backend status; only a content script on
 * https://mail.google.com may report Gmail state, from Phase 5).
 *
 * Responses are validated by the receiver too (`responseSchemas`), so a bug or compromise in one
 * context cannot feed arbitrary data into another.
 */
import { z } from "zod";

import { OP_NAMES } from "./ops";

export type SenderContext = "extension_page" | "gmail_content_script";

const GMAIL_ORIGIN = "https://mail.google.com";

const uuid = z.string().regex(/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/);
const simple = <T extends string>(type: T) => z.object({ type: z.literal(type) }).strict();

export const messageSchemas = {
  "radar/get-status": simple("radar/get-status"),
  "radar/get-backend-status": simple("radar/get-backend-status"),
  "radar/get-session": simple("radar/get-session"),
  "radar/connect-google": z
    .object({ type: z.literal("radar/connect-google"), scopeProfile: z.enum(["base", "assistant", "manage"]).optional() })
    .strict(),
  "radar/sign-out": simple("radar/sign-out"),
  "radar/get-accounts": simple("radar/get-accounts"),
  "radar/sync-now": simple("radar/sync-now"),
  "radar/disconnect-account": z.object({ type: z.literal("radar/disconnect-account"), accountId: uuid }).strict(),
  "radar/list-emails": z
    .object({
      type: z.literal("radar/list-emails"),
      cursor: z.string().max(200).optional(),
      limit: z.number().int().min(1).max(100).optional(),
    })
    .strict(),
  // Allowlisted backend operation (see shared/ops.ts); `input` is validated per op in the worker.
  "radar/op": z.object({ type: z.literal("radar/op"), op: z.enum(OP_NAMES), input: z.unknown() }).strict(),
} as const;

export type MessageType = keyof typeof messageSchemas;
export type RadarMessage = z.infer<(typeof messageSchemas)[MessageType]>;

// Every operation is UI-initiated: only extension pages may send them.
const allowedSenders: Record<MessageType, readonly SenderContext[]> = {
  "radar/get-status": ["extension_page"],
  "radar/get-backend-status": ["extension_page"],
  "radar/get-session": ["extension_page"],
  "radar/connect-google": ["extension_page"],
  "radar/sign-out": ["extension_page"],
  "radar/get-accounts": ["extension_page"],
  "radar/sync-now": ["extension_page"],
  "radar/disconnect-account": ["extension_page"],
  "radar/list-emails": ["extension_page"],
  "radar/op": ["extension_page"],
};

export const backendStatusSchema = z.enum(["ready", "not_ready", "offline"]);
export type BackendStatus = z.infer<typeof backendStatusSchema>;

const errorResponseSchema = z.object({ ok: z.literal(false), error: z.string().max(64) }).strict();

const userView = z.object({ id: uuid, email: z.string().max(320), display_name: z.string().max(500).nullable() }).strict();
export const accountView = z
  .object({
    id: uuid,
    email: z.string().max(320),
    status: z.enum(["active", "reauth_required", "disconnected"]),
    sync_state: z.enum(["pending", "initial_sync", "idle", "error"]),
    initial_sync_completed_at: z.string().nullable(),
    last_synced_at: z.string().nullable(),
    last_sync_error: z.string().max(1000).nullable(),
    email_count: z.number().int().nonnegative(),
    pending_jobs: z.number().int().nonnegative(),
    scopes: z.array(z.string().max(200)).max(50),
  })
  .strict();
export const emailView = z
  .object({
    id: uuid,
    thread_id: uuid,
    from_name: z.string().max(2000).nullable(),
    from_address: z.string().max(320).nullable(),
    subject: z.string().max(2000).nullable(),
    snippet: z.string().max(1000).nullable(),
    internal_date: z.string().max(64),
    is_unread: z.boolean(),
    labels: z.array(z.string().max(200)).max(200),
    has_attachments: z.boolean(),
  })
  .strict();
const ok = <T extends z.ZodRawShape>(shape: T) => z.union([z.object({ ok: z.literal(true), ...shape }).strict(), errorResponseSchema]);

export const responseSchemas = {
  "radar/get-status": ok({ version: z.string().max(32) }),
  "radar/get-backend-status": ok({ status: backendStatusSchema }),
  "radar/get-session": ok({ signedIn: z.boolean(), user: userView.nullable() }),
  "radar/connect-google": ok({ user: userView }),
  "radar/sign-out": ok({}),
  "radar/get-accounts": ok({ accounts: z.array(accountView).max(20) }),
  "radar/sync-now": ok({}),
  "radar/disconnect-account": ok({}),
  "radar/list-emails": ok({ items: z.array(emailView).max(100), next_cursor: z.string().max(200).nullable() }),
  // `data` is re-validated by the caller against OPS[op].output.
  "radar/op": ok({ data: z.unknown() }),
} as const satisfies Record<MessageType, z.ZodType>;

export type AccountView = z.infer<typeof accountView>;
export type EmailView = z.infer<typeof emailView>;
export type UserView = z.infer<typeof userView>;

export type ResponseFor<T extends MessageType> = z.infer<(typeof responseSchemas)[T]>;
export type ErrorResponse = z.infer<typeof errorResponseSchema>;

export type ValidationResult =
  | { ok: true; message: RadarMessage; context: SenderContext }
  | { ok: false; reason: string };

/** Minimal shape of chrome.runtime.MessageSender that validation depends on. */
export interface SenderInfo {
  id?: string | undefined;
  url?: string | undefined;
  origin?: string | undefined;
  tab?: unknown;
}

export function classifySender(sender: SenderInfo, extensionId: string): SenderContext | null {
  if (sender.id !== extensionId) return null;
  const extensionOrigin = `chrome-extension://${extensionId}`;
  const origin = sender.origin ?? (sender.url ? safeOrigin(sender.url) : undefined);
  // Origin is set by Chrome, not the sender, so it cannot be forged by a web page. Our pages may
  // run in the side panel (no tab) or in a regular tab (e.g. opened directly); both are ours.
  if (origin === extensionOrigin) return "extension_page";
  if (sender.tab && origin === GMAIL_ORIGIN) return "gmail_content_script";
  return null;
}

export function validateIncoming(raw: unknown, sender: SenderInfo, extensionId: string): ValidationResult {
  const context = classifySender(sender, extensionId);
  if (!context) return { ok: false, reason: "untrusted_sender" };

  if (typeof raw !== "object" || raw === null || !("type" in raw) || typeof raw.type !== "string") {
    return { ok: false, reason: "malformed" };
  }
  const type = raw.type;
  if (!Object.hasOwn(messageSchemas, type)) return { ok: false, reason: "unknown_type" };
  const messageType = type as MessageType;

  if (!allowedSenders[messageType].includes(context)) return { ok: false, reason: "sender_not_allowed" };

  const parsed = messageSchemas[messageType].safeParse(raw);
  if (!parsed.success) return { ok: false, reason: "invalid_payload" };
  return { ok: true, message: parsed.data, context };
}

function safeOrigin(url: string): string | undefined {
  try {
    // Not URL.origin: for non-special schemes like chrome-extension: some runtimes return "null".
    const parsed = new URL(url);
    return parsed.host ? `${parsed.protocol}//${parsed.host}` : undefined;
  } catch {
    return undefined;
  }
}
