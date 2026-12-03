/** Upgrade features: badge, theme, calendar, notification center, bulk selection, cleanup, tasks. */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { resetRefreshState } from "../../src/background/api";
import { BADGE_COLOR, badgeText, refreshBadge, type BadgeApi } from "../../src/background/badge";
import { saveSession } from "../../src/background/session";
import { CalendarView, visibleRange } from "../../src/features/calendar/CalendarView";
import { InboxView } from "../../src/features/inbox/InboxView";
import { NotificationCenter, targetFor } from "../../src/features/notifications/NotificationCenter";
import { CleanupPanel } from "../../src/features/settings/CleanupPanel";
import { TaskItem } from "../../src/features/tasks/TaskItem";
import { applyTheme, THEME_KEY, useTheme, type ThemeStorage } from "../../src/hooks/useTheme";
import type { NotificationView } from "../../src/shared/ops";
import { fakeOps, jsonResponse, memoryAreas, preferencesData, proposal, summary, task, uid, USER } from "./fakes";

function fakeBadge(): BadgeApi & { text: string; color: string; title: string } {
  const state = { text: "", color: "", title: "" };
  return {
    ...state,
    get text() {
      return state.text;
    },
    get color() {
      return state.color;
    },
    get title() {
      return state.title;
    },
    setBadgeText: async ({ text }) => void (state.text = text),
    setBadgeBackgroundColor: async ({ color }) => void (state.color = color),
    setTitle: async ({ title }) => void (state.title = title),
  };
}

describe("toolbar badge", () => {
  beforeEach(() => resetRefreshState());

  it("formats counts like a messaging app", () => {
    expect(badgeText(0)).toBe("");
    expect(badgeText(7)).toBe("7");
    expect(badgeText(150)).toBe("99+");
  });

  it("shows the unread RADAR notification count, and clears when signed out", async () => {
    const badge = fakeBadge();
    // Signed out: no request, empty badge.
    const noFetch = vi.fn();
    expect(await refreshBadge({ areas: memoryAreas(), fetchImpl: noFetch as unknown as typeof fetch, badge })).toBe(0);
    expect(noFetch).not.toHaveBeenCalled();
    expect(badge.text).toBe("");

    const areas = memoryAreas();
    await saveSession({ accessToken: "rdr_at_x", refreshToken: "rdr_rt_y", expiresIn: 900, user: USER }, areas);
    const fetchImpl = vi.fn(async (url: string) => {
      expect(url).toMatch(/\/notifications\/unread-count$/);
      return jsonResponse(200, { unread: 3 });
    });
    expect(await refreshBadge({ areas, fetchImpl: fetchImpl as unknown as typeof fetch, badge })).toBe(3);
    expect(badge.text).toBe("3");
    expect(badge.color).toBe(BADGE_COLOR);
    expect(badge.title).toBe("RADAR — 3 unread notifications");
  });

  it("keeps the last count when the backend is offline", async () => {
    const badge = fakeBadge();
    await badge.setBadgeText({ text: "2" });
    const areas = memoryAreas();
    await saveSession({ accessToken: "rdr_at_x", refreshToken: "rdr_rt_y", expiresIn: 900, user: USER }, areas);
    const fetchImpl = vi.fn(async () => {
      throw new TypeError("Failed to fetch");
    });
    expect(await refreshBadge({ areas, fetchImpl: fetchImpl as unknown as typeof fetch, badge })).toBe(-1);
    expect(badge.text).toBe("2");
  });
});

describe("theme", () => {
  it("applies data-theme only for an explicit choice", () => {
    const root = document.createElement("html");
    applyTheme("dark", root);
    expect(root.dataset.theme).toBe("dark");
    applyTheme("system", root);
    expect(root.dataset.theme).toBeUndefined();
  });

  it("persists the choice and restores it on the next open", async () => {
    const data: Record<string, unknown> = {};
    const storage: ThemeStorage = {
      get: async (k) => ({ [k]: data[k] }),
      set: async (items) => void Object.assign(data, items),
    };
    const persisted: string[] = [];
    function Probe() {
      const { theme, setTheme } = useTheme(storage, async (t) => void persisted.push(t));
      return (
        <button type="button" onClick={() => setTheme("dark")}>
          theme:{theme}
        </button>
      );
    }
    const first = render(<Probe />);
    fireEvent.click(screen.getByRole("button"));
    expect(screen.getByRole("button")).toHaveTextContent("theme:dark");
    expect(document.documentElement.dataset.theme).toBe("dark");
    await waitFor(() => expect(data[THEME_KEY]).toBe("dark"));
    expect(persisted).toEqual(["dark"]);
    first.unmount();
    applyTheme("system");
    render(<Probe />);
    await waitFor(() => expect(screen.getByRole("button")).toHaveTextContent("theme:dark"));
    applyTheme("system");
  });
});

describe("calendar", () => {
  it("month view spans six full weeks starting on Monday", () => {
    const { start, end, days } = visibleRange("month", new Date(2026, 11, 15));
    expect(days).toHaveLength(42);
    expect(start.getDay()).toBe(1);
    expect(start <= new Date(2026, 11, 1) && end > new Date(2026, 11, 31)).toBe(true);
    expect(visibleRange("week", new Date(2026, 11, 3)).days.map((d) => d.getDate())).toEqual([30, 1, 2, 3, 4, 5, 6]);
  });

  it("shows events and deadlines as different items, and confirms a suggested event", async () => {
    const now = new Date(2026, 11, 3, 9, 0);
    const entryId = uid(1, "0190f0aa-0000-7000-8000-00000000e");
    const entry = {
      id: entryId,
      title: "Project kickoff",
      description: null,
      location: "Room 210",
      kind: "meeting" as const,
      starts_at: new Date(2026, 11, 3, 15, 0).toISOString(),
      ends_at: new Date(2026, 11, 3, 16, 0).toISOString(),
      all_day: false,
      status: "suggested" as const,
      origin: "rules",
      confidence: 0.8,
      evidence: "Our project kickoff meeting is on December 3 at 3:00 PM.",
      source_email_id: uid(9),
      source_subject: "Project kickoff",
      google_event_id: null,
      user_edited: false,
    };
    const deadline = task(2, { title: "Register for AI conference", due_at: new Date(2026, 11, 3, 23, 59).toISOString(), due_precision: "date" });
    const op = fakeOps({
      calendar: () => ({ entries: [entry], deadlines: [deadline] }),
      updateCalendarEntry: (input) => ({ ...entry, ...input.body }) as typeof entry,
    });
    const onOpenEmail = vi.fn();
    render(<CalendarView op={op} onSignedOut={() => undefined} onOpenEmail={onOpenEmail} now={now} />);
    expect(await screen.findByText("Project kickoff")).toBeInTheDocument();
    expect(screen.getByText("Register for AI conference")).toBeInTheDocument();
    expect(screen.getByText(/Deadline/)).toBeInTheDocument();
    expect(screen.getByText("Room 210")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Add to calendar" }));
    await waitFor(() => expect(op.calls.some(([n]) => n === "updateCalendarEntry")).toBe(true));
    expect(op.calls.find(([n]) => n === "updateCalendarEntry")?.[1]).toEqual({ id: entryId, body: { status: "confirmed" } });

    fireEvent.click(screen.getAllByRole("button", { name: /From: Project kickoff/ })[0] as HTMLElement);
    expect(onOpenEmail).toHaveBeenCalledWith(uid(9));

    fireEvent.click(screen.getByRole("button", { name: "Week" }));
    await waitFor(() => expect(op.calls.filter(([n]) => n === "calendar")).toHaveLength(2));
  });
});

describe("notification center", () => {
  const note = (n: number, over: Partial<NotificationView> = {}): NotificationView => ({
    id: uid(n, "0190f0aa-0000-7000-8000-00000000f"),
    kind: "task_new",
    title: `Note ${n}`,
    body: `Body ${n}`,
    ref_type: "task",
    ref_id: null,
    created_at: new Date().toISOString(),
    category: "task",
    read: false,
    ...over,
  });

  it("navigates by reference type", () => {
    expect(targetFor(note(1, { ref_type: "email", ref_id: uid(5) }))).toEqual({ kind: "email", id: uid(5) });
    expect(targetFor(note(1, { ref_type: "calendar_entry" }))).toEqual({ kind: "calendar" });
    expect(targetFor(note(1, { ref_type: null }))).toBeNull();
  });

  it("lists notifications with read state, marks read, dismisses and reports the unread count", async () => {
    let unread = 2;
    const op = fakeOps({
      notificationCenter: () => ({ items: [note(1), note(2, { category: "email", title: "Important email from Ana" })], unread }),
      markNotificationsRead: () => ({ changed: 1, unread: --unread }),
      dismissNotifications: () => ({ changed: 1, unread }),
    });
    const counts: number[] = [];
    const onNavigate = vi.fn();
    render(
      <NotificationCenter op={op} onSignedOut={() => undefined} onNavigate={onNavigate} onUnreadChange={(n) => counts.push(n)} onNeedsPermission={() => undefined} />,
    );
    expect(await screen.findByText("Important email from Ana")).toBeInTheDocument();
    expect(screen.getByText(/2 unread/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: 'Mark "Note 1" as read' }));
    await waitFor(() => expect(counts.at(-1)).toBe(1));
    fireEvent.click(screen.getByRole("button", { name: 'Dismiss "Note 1"' }));
    await waitFor(() => expect(screen.queryByText("Note 1")).not.toBeInTheDocument());

    fireEvent.click(screen.getByRole("button", { name: "Important email from Ana: Body 2" }));
    expect(onNavigate).toHaveBeenCalledWith({ kind: "tasks" });
  });

  it("shows an inbox suggestion inline so it can be approved or dismissed", async () => {
    const p = proposal(7, {
      action_type: "archive_emails",
      summary: "Archive 12 low-priority emails",
      preview: { count: 12, reason: "Low priority", emails: [{ from: "Shop", subject: "Deals" }] },
      consequences: ["Removes them from your Gmail Inbox."],
    });
    const op = fakeOps({
      notificationCenter: () => ({
        items: [note(1, { category: "suggestion", ref_type: "action_proposal", ref_id: p.id, title: "Inbox suggestion — needs your approval" })],
        unread: 1,
      }),
      pendingActions: () => ({ items: [p] }),
      rejectAction: () => ({ ...p, status: "rejected" }),
      markNotificationsRead: () => ({ changed: 1, unread: 0 }),
    });
    render(<NotificationCenter op={op} onSignedOut={() => undefined} onNavigate={() => undefined} onUnreadChange={() => undefined} onNeedsPermission={() => undefined} />);
    const card = await screen.findByRole("group", { name: "Inbox suggestion awaiting approval" });
    expect(within(card).getByText("Archive 12 low-priority emails")).toBeInTheDocument();
    fireEvent.click(within(card).getByRole("button", { name: "Dismiss" }));
    expect(await within(card).findByText("Dismissed. Nothing was changed.")).toBeInTheDocument();
    expect(op.calls.some(([n]) => n === "approveAction")).toBe(false);
  });
});

describe("bulk selection", () => {
  it("selects individual emails, all shown, and all matching the filter", async () => {
    const op = fakeOps({
      emails: () => ({ items: [summary(1), summary(2), summary(3)], next_cursor: "c2" }),
      bulkEmails: (input) => ({ requested: input.body.email_ids?.length ?? 40, applied: input.body.email_ids?.length ?? 40, failed: 0, skipped: 0 }),
    });
    render(<InboxView op={op} onSignedOut={() => undefined} onOpen={() => undefined} refreshKey={0} canManage />);
    const boxes = await screen.findAllByRole("checkbox", { name: /Select email from/ });
    fireEvent.click(boxes[0] as HTMLElement);
    expect(screen.getByText("1 selected")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Mark as read" }));
    await waitFor(() =>
      expect(op.calls.find(([n]) => n === "bulkEmails")?.[1]).toEqual({ body: { action: "mark_read", email_ids: [summary(1).id] } }),
    );

    fireEvent.click(await screen.findByRole("checkbox", { name: "Select all" }));
    expect(screen.getByText("3 selected")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Select all emails matching this filter" }));
    expect(screen.getByText("All matching emails selected")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Move to Trash" }));
    const dialog = screen.getByRole("alertdialog", { name: "Confirm move to Trash" });
    expect(within(dialog).getByText(/Nothing is permanently deleted/)).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: "Move to Trash" }));
    await waitFor(() => expect(op.calls.filter(([n]) => n === "bulkEmails").at(-1)?.[1]).toEqual({ body: { action: "trash", filter: {} } }));
  });

  it("asks for the inbox permission when Gmail refuses", async () => {
    const { RuntimeError } = await import("../../src/services/runtime");
    const op = fakeOps({
      bulkEmails: () => {
        throw new RuntimeError("scope_required");
      },
    });
    const onNeedsPermission = vi.fn();
    render(<InboxView op={op} onSignedOut={() => undefined} onOpen={() => undefined} refreshKey={0} onNeedsPermission={onNeedsPermission} />);
    fireEvent.click((await screen.findAllByRole("checkbox", { name: /Select email from/ }))[0] as HTMLElement);
    fireEvent.click(screen.getByRole("button", { name: "Archive" }));
    expect(await screen.findByText("RADAR needs permission to change emails in Gmail.")).toBeInTheDocument();
    expect(onNeedsPermission).toHaveBeenCalled();
  });
});

describe("cleanup settings", () => {
  it("previews, confirms before trashing, and can undo a run", async () => {
    const runId = uid(3, "0190f0aa-0000-7000-8000-00000000d");
    const run = {
      id: runId,
      trigger: "manual" as const,
      status: "completed" as const,
      categories: ["promotions"],
      older_than_days: 30,
      candidates: 2,
      trashed: 2,
      protected: 1,
      error: null,
      started_at: new Date().toISOString(),
      finished_at: new Date().toISOString(),
      undone_at: null,
      can_undo: true,
    };
    const op = fakeOps({
      cleanupPreview: () => ({
        enabled: true,
        categories: ["promotions"],
        older_than_days: 30,
        candidates: 2,
        protected: 1,
        total_in_categories: 3,
        sample: [
          { id: uid(1), from_name: "Shop", from_address: null, subject: "Weekly deals", internal_date: new Date().toISOString(), category: "promotions" },
        ],
        can_manage_inbox: true,
        last_run_at: null,
        next_run_at: null,
      }),
      cleanupRun: () => run,
      cleanupUndo: () => ({ ...run, status: "undone" as const, can_undo: false }),
    });
    const onSave = vi.fn(async () => undefined);
    render(<CleanupPanel op={op} onSignedOut={() => undefined} prefs={preferencesData({ cleanup_enabled: true })} onSave={onSave} onNeedsPermission={() => undefined} />);
    expect(await screen.findByText(/would move to Trash/)).toBeInTheDocument();
    expect(screen.getByText(/1 kept/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Clean up now" }));
    expect(op.calls.some(([n]) => n === "cleanupRun")).toBe(false); // nothing happens before confirmation
    fireEvent.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Move to Trash" }));
    expect(await screen.findByText(/2 moved to Trash/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Undo" }));
    expect(await screen.findByText(/2 restored/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("switch", { name: "Automatic cleanup" }));
    expect(onSave).toHaveBeenCalledWith({ cleanup_enabled: false });
  });
});

describe("tasks", () => {
  it("asks to confirm uncertain tasks and supports edit and delete", async () => {
    const t = task(1, { status: "suggested", confidence: 0.45, evidence: "Please submit your documents by 10/12.", category: "document", due_precision: "vague", due_text: "10/12" });
    const op = fakeOps({
      updateTask: (input) => ({ ...t, ...input.body, user_edited: true }) as typeof t,
      deleteTask: () => null,
    });
    const changed = vi.fn();
    const deleted = vi.fn();
    render(
      <ul>
        <TaskItem task={t} op={op} onChanged={changed} onDeleted={deleted} />
      </ul>,
    );
    expect(screen.getByText("Unsure — please check")).toBeInTheDocument();
    expect(screen.getByText("Documents")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Edit" }));
    fireEvent.change(screen.getByLabelText("Task title"), { target: { value: "Send transcripts" } });
    await act(async () => fireEvent.click(screen.getByRole("button", { name: "Save" })));
    expect(op.calls.find(([n]) => n === "updateTask")?.[1]).toMatchObject({ id: t.id, body: { title: "Send transcripts", category: "document" } });
    fireEvent.click(screen.getByRole("button", { name: `Delete ${t.title}` }));
    await waitFor(() => expect(deleted).toHaveBeenCalledWith(t.id));
  });
});
