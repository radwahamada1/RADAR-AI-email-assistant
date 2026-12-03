/**
 * Reminder notifications (Phase 7). A chrome.alarms alarm wakes the worker every 2 minutes; if
 * the user is signed in, it fetches pending reminders from the backend, shows them with
 * chrome.notifications, then acknowledges them so they are shown once. Notification text comes
 * from the backend (deadline titles only, never email bodies) and is length-capped here.
 */
import { z } from "zod";

import { authorizedCall, SignedOutError, type ApiDeps } from "./api";
import { BackendError, parseBody } from "./backend";
import { getRefreshToken } from "./session";

export const ALARM = "radar-reminders";
export const PERIOD_MINUTES = 2; // also refreshes the toolbar badge (badge.ts)

const listSchema = z.object({
  items: z
    .array(
      z.object({
        id: z.string().regex(/^[0-9a-f-]{36}$/),
        kind: z.string().max(32),
        title: z.string().max(200),
        body: z.string().max(500),
      }),
    )
    .max(20),
});

export interface NotifierDeps extends ApiDeps {
  show?: (id: string, title: string, message: string) => Promise<void>;
}

const chromeShow = async (id: string, title: string, message: string) => {
  await chrome.notifications.create(`radar:${id}`, {
    type: "basic",
    iconUrl: chrome.runtime.getURL("icons/icon-128.png"),
    title: title.slice(0, 100),
    message: message.slice(0, 300),
    priority: 1,
  });
};

/** Fetch, show and acknowledge pending reminders. Returns how many were shown. */
export async function checkReminders(deps: NotifierDeps = {}): Promise<number> {
  if (!(await getRefreshToken(deps.areas))) return 0; // signed out: nothing to do, no network
  try {
    const list = parseBody(listSchema, await authorizedCall("notifications", {}, deps));
    if (list.items.length === 0) return 0;
    const show = deps.show ?? chromeShow;
    for (const n of list.items) await show(n.id, n.title, n.body);
    await authorizedCall("notificationsAck", { body: { ids: list.items.map((n) => n.id) } }, deps);
    return list.items.length;
  } catch (error) {
    if (error instanceof SignedOutError || error instanceof BackendError) return 0; // retry next alarm
    throw error;
  }
}

export function scheduleReminders(): void {
  void chrome.alarms.get(ALARM).then((existing) => {
    // Recreate when the period changed (an update shortened it from 15 to 2 minutes).
    if (!existing || existing.periodInMinutes !== PERIOD_MINUTES) {
      void chrome.alarms.create(ALARM, { periodInMinutes: PERIOD_MINUTES, delayInMinutes: 1 });
    }
  });
}
