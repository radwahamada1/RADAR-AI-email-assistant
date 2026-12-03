import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { RuntimeError } from "../../src/services/runtime";
import { App } from "../../src/sidepanel/App";
import { dueLabel } from "../../src/utils/format";
import { account, dashboardData, detail, fakeApi, fakeOps, job, proposal, summary, task, USER } from "./fakes";

const signedIn = (op: ReturnType<typeof fakeOps>, extra = {}) => fakeApi({ getSession: async () => USER, op, ...extra });
const soon = (hours: number) => new Date(Date.now() + hours * 3_600_000).toISOString();

describe("deadline wording", () => {
  const now = new Date("2026-11-26T12:00:00Z");
  it("never claims more precision than the email gave", () => {
    expect(dueLabel("2026-12-01T00:00:00Z", "vague", "next week", now)).toBe("“next week”");
    expect(dueLabel(null, "none", null, now)).toBe("No deadline");
    expect(dueLabel("2026-11-26T14:00:00Z", "datetime", null, now)).toBe("Due in 2 h");
    expect(dueLabel("2026-11-26T11:00:00Z", "datetime", null, now)).toMatch(/^Overdue/);
  });
});

describe("Today", () => {
  it("shows deadlines, interviews, important email and pending approvals", async () => {
    const op = fakeOps({
      dashboard: () =>
        dashboardData({
          due_today: [task(1, { title: "Send the report", due_at: soon(3), due_precision: "datetime" })],
          upcoming_interviews: [job(1, { company: "Northwind", status: "interviewing", next_interview_at: soon(20) })],
          important: [summary(7, { subject: "Contract signature", priority_level: "critical" })],
          pending_approvals: 2,
          unread_count: 5,
        }),
      updateTask: (input) => task(1, { status: input.body.status ?? "confirmed" }),
    });
    render(<App api={signedIn(op)} />);
    expect(await screen.findByText("Send the report")).toBeInTheDocument();
    expect(screen.getByText("Northwind")).toBeInTheDocument();
    expect(screen.getByText("Contract signature")).toBeInTheDocument();
    expect(screen.getByText("2 actions waiting for your approval")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Done" }));
    await waitFor(() => expect(screen.queryByText("Send the report")).toBeNull());
    expect(op.calls).toContainEqual(["updateTask", { id: task(1).id, body: { status: "done" } }]);
    // opening an email shows its detail
    fireEvent.click(screen.getByRole("button", { name: /Contract signature/ }));
    expect(await screen.findByRole("heading", { name: /Subject 7/ })).toBeInTheDocument();
  });
});

describe("email detail", () => {
  it("shows the grounded insight and lets the user correct labels", async () => {
    const op = fakeOps({
      emails: () => ({ items: [summary(3)], next_cursor: null }),
      emailDetail: () => detail(3, { priority_reasons: [{ factor: "deadline_soon", points: 20 }] }),
    });
    render(<App api={signedIn(op)} />);
    fireEvent.click(await screen.findByRole("tab", { name: "Inbox" }));
    fireEvent.click(await screen.findByRole("button", { name: /Subject 3/ }));
    expect(await screen.findByText("Insight summary 3")).toBeInTheDocument();
    expect(screen.getByText("“send the report by Friday”")).toBeInTheDocument();
    expect(screen.getByText("Deadline soon")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Fix labels" }));
    fireEvent.click(screen.getByLabelText("Finance"));
    fireEvent.click(screen.getByLabelText("Business"));
    fireEvent.click(screen.getByRole("button", { name: "Save labels" }));
    expect(await screen.findByText(/RADAR will learn/)).toBeInTheDocument();
    expect(op.calls).toContainEqual(["correctLabels", { id: summary(3).id, body: { labels: ["finance"] } }]);
    fireEvent.click(screen.getByRole("button", { name: "Back" }));
    expect(await screen.findByRole("list", { name: "Email" })).toBeInTheDocument();
  });

  it("offers analysis when there is no insight", async () => {
    const op = fakeOps({
      emails: () => ({ items: [summary(4)], next_cursor: null }),
      emailDetail: () => detail(4, { insight: null, insight_state: "skipped" }),
    });
    render(<App api={signedIn(op)} />);
    fireEvent.click(await screen.findByRole("tab", { name: "Inbox" }));
    fireEvent.click(await screen.findByRole("button", { name: /Subject 4/ }));
    fireEvent.click(await screen.findByRole("button", { name: "Analyse with AI" }));
    expect(await screen.findByText(/RADAR is analysing/)).toBeInTheDocument();
  });
});

describe("Tasks and Jobs", () => {
  it("adds a task and groups suggested ones", async () => {
    const op = fakeOps({
      tasks: () => ({ items: [task(1, { status: "suggested", title: "Book flights" })] }),
      createTask: (input) => task(2, { title: input.body.title }),
    });
    render(<App api={signedIn(op)} />);
    fireEvent.click(await screen.findByRole("tab", { name: "Tasks" }));
    expect(await screen.findByText("Suggested by RADAR")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("New task"), { target: { value: "Call the bank" } });
    fireEvent.click(screen.getByRole("button", { name: "Add" }));
    expect(await screen.findByText("Call the bank")).toBeInTheDocument();
  });

  it("tracks applications and changes their status", async () => {
    const op = fakeOps({
      jobs: () => ({ items: [job(1, { company: "Northwind" })] }),
      updateJob: (input) => job(1, { company: "Northwind", status: input.body.status ?? "applied" }),
    });
    render(<App api={signedIn(op)} />);
    fireEvent.click(await screen.findByRole("tab", { name: "Jobs" }));
    const select = await screen.findByLabelText("Status for Northwind");
    fireEvent.change(select, { target: { value: "interviewing" } });
    await waitFor(() => expect(screen.getByLabelText("Status for Northwind")).toHaveValue("interviewing"));
  });
});

describe("Assistant", () => {
  it("chats and executes a proposal only when the user approves it, with its hash", async () => {
    const p = proposal(1);
    const op = fakeOps({
      assistantSend: () => ({
        conversation_id: "0190f0aa-0000-7000-8000-0000000000d1",
        message: {
          id: "0190f0aa-0000-7000-8000-0000000000d2",
          role: "assistant",
          content: "I prepared a draft. Please review it.",
          created_at: "2026-11-26T09:00:00Z",
          email_ids: [],
          proposals: [p],
        },
      }),
      approveAction: () => ({ ...p, status: "executed", result: { id: "d1", link: "https://mail.google.com/mail/u/0/#drafts" } }),
    });
    render(<App api={signedIn(op)} />);
    fireEvent.click(await screen.findByRole("tab", { name: "Assistant" }));
    fireEvent.change(await screen.findByLabelText("Message"), { target: { value: "Reply to Priya" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    const card = await screen.findByRole("group", { name: "Draft reply awaiting approval" });
    expect(within(card).getByText("Tuesday works.")).toBeInTheDocument();
    expect(within(card).getByText("Nothing is sent.")).toBeInTheDocument();
    expect(op.calls.some(([name]) => name === "approveAction")).toBe(false);
    fireEvent.click(within(card).getByRole("button", { name: "Approve & save draft" }));
    expect(await within(card).findByText(/Draft saved in Gmail/)).toBeInTheDocument();
    expect(op.calls).toContainEqual(["approveAction", { id: p.id, body: { args_hash: p.args_hash } }]);
  });

  it("shows warnings, handles rejection and missing permission", async () => {
    const event = proposal(2, {
      action_type: "create_calendar_event",
      preview: { title: "Interview", start: "2026-12-01T14:00:00Z", attendees: ["priya@example.com"] },
      warnings: ["Google will email an invitation to: priya@example.com."],
    });
    const draft = proposal(3);
    const op = fakeOps({
      pendingActions: () => ({ items: [event, draft] }),
      rejectAction: () => ({ ...event, status: "rejected" }),
      approveAction: () => {
        throw new RuntimeError("scope_required");
      },
    });
    render(<App api={signedIn(op)} />);
    fireEvent.click(await screen.findByRole("tab", { name: "Assistant" }));
    const card = await screen.findByRole("group", { name: "Calendar event awaiting approval" });
    expect(within(card).getByRole("note")).toHaveTextContent("invitation");
    fireEvent.click(within(card).getByRole("button", { name: "Reject" }));
    await waitFor(() => expect(screen.queryByRole("group", { name: "Calendar event awaiting approval" })).toBeNull());
    fireEvent.click(screen.getByRole("button", { name: "Approve & save draft" }));
    // missing Google permission opens Settings, where it can be granted
    expect(await screen.findByRole("heading", { name: "Settings" })).toBeInTheDocument();
  });

  it("explains when AI is not configured", async () => {
    const op = fakeOps({
      capabilities: () => ({ google: true, ai: false, ai_model: null, can_create_drafts: false, can_create_events: false, can_manage_inbox: false }),
    });
    render(<App api={signedIn(op)} />);
    fireEvent.click(await screen.findByRole("tab", { name: "Assistant" }));
    expect(await screen.findByText("Assistant unavailable")).toBeInTheDocument();
  });
});

describe("Settings", () => {
  it("toggles preferences, manages important senders and enables assistant actions", async () => {
    const connectGoogle = vi.fn(async () => USER);
    const op = fakeOps({
      addSenderRule: (input) => ({ id: "0190f0aa-0000-7000-8000-0000000000e1", pattern: input.body.pattern, effect: "important" }),
      deleteSenderRule: () => null,
    });
    render(<App api={signedIn(op, { connectGoogle, getAccounts: async () => [account()] })} />);
    fireEvent.click(await screen.findByRole("button", { name: "Settings" }));
    const ai = await screen.findByRole("switch", { name: /AI summaries/ });
    fireEvent.click(ai);
    await waitFor(() => expect(op.calls).toContainEqual(["updatePreferences", { body: { ai_enabled: false } }]));
    fireEvent.change(screen.getByLabelText("Sender address or domain"), { target: { value: "Boss@Company.com" } });
    fireEvent.click(screen.getByRole("button", { name: "Add" }));
    expect(await screen.findByText("boss@company.com")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Remove boss@company.com" }));
    await waitFor(() => expect(screen.queryByText("boss@company.com")).toBeNull());
    fireEvent.click(screen.getByRole("button", { name: "Allow drafts and calendar events" }));
    await waitFor(() => expect(connectGoogle).toHaveBeenCalledWith("assistant"));
  });
});
