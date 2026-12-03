/**
 * Toolbar badge: the number of unread RADAR notifications (not Gmail's unread-mail count).
 *
 * Lives in the service worker, so it updates while the side panel is closed: the reminders
 * alarm refreshes it every few minutes, and any panel operation that changes notification state
 * (read, dismiss, open the Notification Center) refreshes it immediately. Signed out → cleared.
 * Uses chrome.action (no extra permission).
 */
import { z } from "zod";

import { authorizedCall, SignedOutError, type ApiDeps } from "./api";
import { BackendError, parseBody } from "./backend";
import { getRefreshToken } from "./session";

export const BADGE_COLOR = "#d93025"; // Gmail's notification red
const countSchema = z.object({ unread: z.number().int().nonnegative() });

export interface BadgeApi {
  setBadgeText(details: { text: string }): Promise<void>;
  setBadgeBackgroundColor(details: { color: string }): Promise<void>;
  setTitle(details: { title: string }): Promise<void>;
}

const chromeBadge = (): BadgeApi => chrome.action;

export function badgeText(count: number): string {
  if (count <= 0) return "";
  return count > 99 ? "99+" : String(count);
}

export async function showCount(count: number, api: BadgeApi = chromeBadge()): Promise<void> {
  await api.setBadgeBackgroundColor({ color: BADGE_COLOR });
  await api.setBadgeText({ text: badgeText(count) });
  await api.setTitle({
    title: count > 0 ? `RADAR — ${count} unread notification${count === 1 ? "" : "s"}` : "Open RADAR",
  });
}

/** Fetch the unread count and show it. Returns the count shown (0 when signed out/offline). */
export async function refreshBadge(deps: ApiDeps & { badge?: BadgeApi } = {}): Promise<number> {
  const api = deps.badge ?? chromeBadge();
  if (!(await getRefreshToken(deps.areas))) {
    await showCount(0, api);
    return 0;
  }
  try {
    const { unread } = parseBody(countSchema, await authorizedCall("notificationsUnread", {}, deps));
    await showCount(unread, api);
    return unread;
  } catch (error) {
    if (error instanceof SignedOutError) {
      await showCount(0, api);
      return 0;
    }
    if (error instanceof BackendError) return -1; // offline: keep the last known count
    throw error;
  }
}

/** Ops after which the badge must be recomputed right away. */
export const BADGE_OPS: ReadonlySet<string> = new Set([
  "notificationCenter",
  "markNotificationsRead",
  "dismissNotifications",
  "approveAction",
  "rejectAction",
  "cleanupRun",
  "cleanupUndo",
]);
