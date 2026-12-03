/** Human-readable messages for error codes coming from the service worker. */
const MESSAGES: Record<string, string> = {
  cancelled: "Sign-in was cancelled.",
  access_denied: "Google access was not granted.",
  scope_required: "RADAR needs read access to Gmail. Please allow it on Google's consent screen.",
  state_mismatch: "Sign-in could not be verified. Please try again.",
  invalid_redirect: "Sign-in could not be verified. Please try again.",
  invalid_oauth_state: "Google sign-in could not be completed (expired or already used). Please try again.",
  google_not_configured: "Google sign-in is not configured on this RADAR server.",
  offline: "Can't reach the RADAR server.",
  signed_out: "Your session ended. Please connect again.",
  rate_limited: "Too many requests. Please wait a moment.",
  reauth_required: "Google access expired. Reconnect your account.",
  timeout: "This is taking too long. Please try again.",
  google_error: "Google could not complete sign-in for this account. Please try again.",
  google_client_misconfigured:
    "Google rejected RADAR's OAuth client (client ID, secret or redirect URI). The RADAR server log names the exact problem.",
  backend_error: "RADAR's server could not complete sign-in. Check the RADAR server log, then try again.",
  invalid_response: "RADAR's server sent an unexpected response. Is the extension up to date with the server?",
  internal_error: "Something went wrong in the extension. Reload it on chrome://extensions and try again.",
  ai_not_configured: "The AI assistant is not configured on this RADAR server.",
  proposal_invalid: "This action can no longer be approved. Ask the assistant again.",
  not_found: "That item no longer exists.",
  invalid_request: "That request was not valid.",
  upstream_error: "Google could not be reached. Please try again.",
  bad_request: "That request was not valid.",
  validation_error: "Some values were not valid. Please check them.",
};

/** Scope errors depend on which feature asked for the permission. */
export function scopeMessage(feature: "read" | "assistant" | "manage"): string {
  if (feature === "manage") return "RADAR needs permission to change emails in Gmail (Settings → Inbox actions).";
  if (feature === "assistant") return "Allow drafts and calendar events in Settings first.";
  return MESSAGES.scope_required as string;
}

export function errorMessage(code: string): string {
  return MESSAGES[code] ?? "Something went wrong. Please try again.";
}

/** "14:05" today, "Mon" this week, "12 Mar" this year, else "12 Mar 2025". */
export function shortDate(iso: string, now: Date = new Date()): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  const sameDay = date.toDateString() === now.toDateString();
  if (sameDay) return date.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
  const days = (now.getTime() - date.getTime()) / 86_400_000;
  if (days >= 0 && days < 6) return date.toLocaleDateString(undefined, { weekday: "short" });
  if (date.getFullYear() === now.getFullYear()) {
    return date.toLocaleDateString(undefined, { day: "numeric", month: "short" });
  }
  return date.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
}

export function relativeTime(iso: string | null, now: Date = new Date()): string {
  if (!iso) return "never";
  const seconds = Math.round((new Date(iso).getTime() - now.getTime()) / 1000);
  const rtf = new Intl.RelativeTimeFormat(undefined, { numeric: "auto" });
  const abs = Math.abs(seconds);
  if (abs < 45) return "just now";
  if (abs < 3600) return rtf.format(Math.round(seconds / 60), "minute");
  if (abs < 86_400) return rtf.format(Math.round(seconds / 3600), "hour");
  return rtf.format(Math.round(seconds / 86_400), "day");
}

/** Deadline wording that never claims more precision than the email gave. */
export function dueLabel(dueAt: string | null, precision: string, dueText: string | null, now: Date = new Date()): string {
  if (!dueAt || precision === "none") return dueText ? `“${dueText}”` : "No deadline";
  if (precision === "vague" || precision === "week") return dueText ? `“${dueText}”` : "Sometime soon";
  const due = new Date(dueAt);
  const ms = due.getTime() - now.getTime();
  const days = Math.round(ms / 86_400_000);
  if (precision === "date") {
    const startOfToday = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
    const dayDiff = Math.round((new Date(due.getFullYear(), due.getMonth(), due.getDate()).getTime() - startOfToday) / 86_400_000);
    if (dayDiff < 0) return `Overdue by ${-dayDiff} day${dayDiff === -1 ? "" : "s"}`;
    if (dayDiff === 0) return "Due today";
    if (dayDiff === 1) return "Due tomorrow";
    return `Due in ${dayDiff} days`;
  }
  if (ms < 0) return `Overdue (${shortDate(dueAt, now)})`;
  if (ms < 3_600_000) return `Due in ${Math.max(1, Math.round(ms / 60_000))} min`;
  if (ms < 86_400_000) return `Due in ${Math.round(ms / 3_600_000)} h`;
  return `Due in ${days} day${days === 1 ? "" : "s"}`;
}

export function isOverdue(dueAt: string | null, precision: string, now: Date = new Date()): boolean {
  if (!dueAt || (precision !== "date" && precision !== "datetime")) return false;
  return dueLabel(dueAt, precision, null, now).startsWith("Overdue");
}
