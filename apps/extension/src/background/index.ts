/**
 * MV3 service worker. Chrome terminates it when idle, so it holds no durable state in memory:
 * durable work lives in the backend, small per-user state in chrome.storage.
 *
 * Responsibilities:
 *  - make the toolbar icon open the RADAR side panel,
 *  - receive messages from extension contexts, validate them, route them,
 *  - be the only context that talks to the RADAR backend,
 *  - show deadline/interview reminders (chrome.alarms + chrome.notifications).
 */
import { validateIncoming } from "../shared/messages";
import { refreshBadge } from "./badge";
import { ALARM, checkReminders, scheduleReminders } from "./notifications";
import { defaultDeps, route } from "./router";

function enableSidePanelOnActionClick(): void {
  chrome.sidePanel.setPanelBehavior({ openPanelOnActionClick: true }).catch(() => {
    // Only fails on Chrome versions without the Side Panel API, excluded by minimum_chrome_version.
  });
}

// Set on install/update and on every worker start, so the behaviour survives profile restarts.
chrome.runtime.onInstalled.addListener(enableSidePanelOnActionClick);
chrome.runtime.onStartup.addListener(enableSidePanelOnActionClick);
enableSidePanelOnActionClick();
scheduleReminders();
void refreshBadge().catch(() => undefined); // worker start: show the current count at once

chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name !== ALARM) return;
  // Reminders first (they may add notifications), then the badge, even if reminders failed.
  void checkReminders()
    .catch(() => undefined)
    .finally(() => void refreshBadge().catch(() => undefined));
});
chrome.notifications.onClicked.addListener((id) => {
  void chrome.notifications.clear(id);
  // A notification click is a user gesture: open RADAR so the user lands on the item.
  void chrome.windows
    .getLastFocused()
    .then((w) => (w.id !== undefined ? chrome.sidePanel.open({ windowId: w.id }) : undefined))
    .catch(() => undefined);
});

chrome.runtime.onMessage.addListener((raw: unknown, sender, sendResponse) => {
  const result = validateIncoming(raw, sender, chrome.runtime.id);
  if (!result.ok) {
    // Do not echo the payload back; report only a reason code.
    sendResponse({ ok: false, error: result.reason });
    return false;
  }
  route(result.message, defaultDeps(chrome.runtime.getManifest().version))
    .then(sendResponse)
    .catch(() => sendResponse({ ok: false, error: "internal_error" }));
  return true; // keep the channel open for the async response
});
