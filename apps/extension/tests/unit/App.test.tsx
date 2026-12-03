import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { RuntimeError } from "../../src/services/runtime";
import { App } from "../../src/sidepanel/App";
import { account, fakeApi, fakeOps, summary, USER } from "./fakes";

describe("App shell", () => {
  it("shows the brand, all sections and backend status", async () => {
    render(<App api={fakeApi()} />);
    expect(screen.getByText("RADAR")).toBeInTheDocument();
    for (const name of ["Today", "Inbox", "Tasks", "Jobs", "Assistant"]) {
      expect(screen.getByRole("tab", { name })).toBeInTheDocument();
    }
    expect(await screen.findByText("Connected")).toBeInTheDocument();
  });

  it.each([
    ["offline", "Backend offline"],
    ["not_ready", "Backend starting"],
  ] as const)("reports %s backend state", async (state, label) => {
    render(<App api={fakeApi({ getBackendStatus: async () => state })} />);
    expect(await screen.findByText(label)).toBeInTheDocument();
  });

  it("switches sections with arrow keys", async () => {
    render(<App api={fakeApi()} />);
    await screen.findByRole("button", { name: "Connect Gmail" });
    fireEvent.click(screen.getByRole("tab", { name: "Jobs" }));
    fireEvent.keyDown(screen.getByRole("tab", { name: "Jobs" }), { key: "ArrowRight" });
    expect(screen.getByRole("tab", { name: "Assistant" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("button", { name: "Connect Gmail" })).toBeInTheDocument();
  });
});

describe("connecting Gmail", () => {
  it("signed-out users see the connect card with privacy commitments", async () => {
    render(<App api={fakeApi()} />);
    expect(await screen.findByRole("button", { name: "Connect Gmail" })).toBeInTheDocument();
    expect(screen.getByText(/Read-only access/)).toBeInTheDocument();
    expect(screen.getByText(/Full email bodies aren't stored/)).toBeInTheDocument();
  });

  it("connects, then shows the account and sync status", async () => {
    let resolve: (u: typeof USER) => void = () => {};
    const api = fakeApi({ connectGoogle: vi.fn(() => new Promise<typeof USER>((r) => (resolve = r))) });
    render(<App api={api} />);
    fireEvent.click(await screen.findByRole("button", { name: "Connect Gmail" }));
    expect(screen.getByRole("button", { name: "Waiting for Google…" })).toBeDisabled();
    resolve(USER);
    expect(await screen.findByText("ada@example.com")).toBeInTheDocument();
    expect(screen.getByText(/Up to date · 42 emails/)).toBeInTheDocument();
  });

  it("explains why connecting failed", async () => {
    const api = fakeApi({ connectGoogle: vi.fn(async () => Promise.reject(new RuntimeError("scope_required"))) });
    render(<App api={api} />);
    fireEvent.click(await screen.findByRole("button", { name: "Connect Gmail" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("RADAR needs read access to Gmail");
    expect(screen.getByRole("button", { name: "Connect Gmail" })).toBeEnabled();
  });

  it("shows syncing progress and reconnect prompts", async () => {
    const api = fakeApi({
      getSession: async () => USER,
      getAccounts: vi.fn(async () => [account({ sync_state: "initial_sync", email_count: 7, pending_jobs: 1 })]),
    });
    const { unmount } = render(<App api={api} />);
    expect(await screen.findByText(/Syncing your inbox… 7 emails/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Sync now" })).toBeDisabled();
    unmount();

    const connectGoogle = vi.fn(async () => USER);
    render(<App api={fakeApi({ getSession: async () => USER, connectGoogle, getAccounts: async () => [account({ status: "reauth_required" })] })} />);
    expect(await screen.findByText(/Google access expired/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Reconnect" }));
    await waitFor(() => expect(connectGoogle).toHaveBeenCalled());
  });

  it("sync now asks the worker and refreshes", async () => {
    const api = fakeApi({ getSession: async () => USER });
    render(<App api={api} />);
    fireEvent.click(await screen.findByRole("button", { name: "Sync now" }));
    await waitFor(() => expect(api.syncNow).toHaveBeenCalled());
    await waitFor(() => expect(api.getAccounts).toHaveBeenCalledTimes(2));
  });

  it("returns to the connect card when the session expires", async () => {
    const api = fakeApi({
      getSession: async () => USER,
      getAccounts: vi.fn(async () => Promise.reject(new RuntimeError("signed_out"))),
    });
    render(<App api={api} />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Your session ended");
  });
});

describe("inbox", () => {
  it("lists classified email as text, filters and pages with Load more", async () => {
    let page = 0;
    const op = fakeOps({
      emails: (input) => {
        page += 1;
        if (input.query.cursor === "c1") return { items: [summary(3)], next_cursor: null };
        return {
          items: [summary(1, { priority_level: "high" }), summary(2, { subject: "<img src=x onerror=alert(1)>" })],
          next_cursor: "c1",
        };
      },
    });
    render(<App api={fakeApi({ getSession: async () => USER, op })} />);
    fireEvent.click(await screen.findByRole("tab", { name: "Inbox" }));
    const list = await screen.findByRole("list", { name: "Email" });
    expect(within(list).getAllByRole("listitem")).toHaveLength(2);
    expect(screen.getByText("Summary 1")).toBeInTheDocument();
    expect(screen.getByText("high")).toBeInTheDocument();
    // Untrusted subject is rendered as literal text, never as HTML.
    expect(screen.getByText("<img src=x onerror=alert(1)>")).toBeInTheDocument();
    expect(document.querySelector("img[src='x']")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Load more" }));
    await waitFor(() => expect(within(list).getAllByRole("listitem")).toHaveLength(3));
    expect(screen.queryByRole("button", { name: "Load more" })).toBeNull();

    fireEvent.change(screen.getByLabelText("Filter"), { target: { value: "important" } });
    // "Important" = high/critical priority OR Gmail's Important/Starred (server-side flag).
    await waitFor(() => expect(op.calls.at(-1)).toEqual(["emails", { query: { limit: 25, important: true } }]));
    fireEvent.change(screen.getByLabelText("Filter"), { target: { value: "finance" } });
    await waitFor(() => expect(op.calls.at(-1)).toEqual(["emails", { query: { limit: 25, category: "finance" } }]));
    expect(page).toBeGreaterThanOrEqual(4);
  });

  it("shows empty and error states", async () => {
    const { unmount } = render(
      <App api={fakeApi({ getSession: async () => USER, op: fakeOps({ emails: () => ({ items: [], next_cursor: null }) }) })} />,
    );
    fireEvent.click(await screen.findByRole("tab", { name: "Inbox" }));
    expect(await screen.findByText(/No email synced yet/)).toBeInTheDocument();
    unmount();

    const failing = fakeOps({
      emails: () => {
        throw new RuntimeError("offline");
      },
    });
    render(<App api={fakeApi({ getSession: async () => USER, op: failing })} />);
    fireEvent.click(await screen.findByRole("tab", { name: "Inbox" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Can't reach the RADAR server");
  });
});

describe("settings", () => {
  it("disconnect requires confirmation", async () => {
    const api = fakeApi({ getSession: async () => USER });
    render(<App api={api} />);
    await screen.findByText(/Up to date/);
    fireEvent.click(screen.getByRole("button", { name: "Settings" }));
    fireEvent.click(await screen.findByRole("button", { name: "Disconnect" }));
    expect(screen.getByRole("alertdialog")).toHaveTextContent("deletes its copy of your email data");
    expect(api.disconnectAccount).not.toHaveBeenCalled();
    fireEvent.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Disconnect" }));
    await waitFor(() => expect(api.disconnectAccount).toHaveBeenCalledWith(account().id));
  });

  it("sign out returns to the connect card", async () => {
    const api = fakeApi({ getSession: async () => USER });
    render(<App api={api} />);
    await screen.findByText(/Up to date/);
    fireEvent.click(screen.getByRole("button", { name: "Settings" }));
    fireEvent.click(screen.getByRole("button", { name: "Sign out of RADAR" }));
    expect(await screen.findByRole("button", { name: "Connect Gmail" })).toBeInTheDocument();
    expect(api.signOut).toHaveBeenCalled();
  });
});
