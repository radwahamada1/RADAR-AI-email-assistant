import { describe, expect, it, vi } from "vitest";

import { SignedOutError } from "../../src/background/api";
import { ConnectError } from "../../src/background/auth";
import { BackendError } from "../../src/background/backend";
import { errorCode, route, type RouterDeps } from "../../src/background/router";
import { getAccounts, getBackendStatus, request, RuntimeError } from "../../src/services/runtime";
import { account, email, USER } from "./fakes";

function deps(overrides: Partial<RouterDeps> = {}): RouterDeps {
  return {
    version: "1.2.3",
    getBackendStatus: vi.fn(async () => "ready" as const),
    connectGoogle: vi.fn(async () => USER),
    getUser: vi.fn(async () => USER),
    api: {
      listAccounts: vi.fn(async () => [account()]),
      listEmails: vi.fn(async () => ({ items: [email(1)], next_cursor: null })),
      requestSync: vi.fn(async () => undefined),
      disconnectAccount: vi.fn(async () => undefined),
      signOut: vi.fn(async () => undefined),
      runOp: vi.fn(async () => ({ items: [] })),
    },
    ...overrides,
  };
}

describe("router", () => {
  it("answers each message type", async () => {
    const d = deps();
    expect(await route({ type: "radar/get-status" }, d)).toEqual({ ok: true, version: "1.2.3" });
    expect(await route({ type: "radar/get-backend-status" }, d)).toEqual({ ok: true, status: "ready" });
    expect(await route({ type: "radar/get-session" }, d)).toEqual({ ok: true, signedIn: true, user: USER });
    expect(await route({ type: "radar/connect-google" }, d)).toEqual({ ok: true, user: USER });
    expect(await route({ type: "radar/get-accounts" }, d)).toEqual({ ok: true, accounts: [account()] });
    expect(await route({ type: "radar/list-emails", cursor: "c" }, d)).toEqual({ ok: true, items: [email(1)], next_cursor: null });
    expect(d.api.listEmails).toHaveBeenCalledWith({ cursor: "c", limit: undefined }, undefined);
    await route({ type: "radar/disconnect-account", accountId: account().id }, d);
    expect(d.api.disconnectAccount).toHaveBeenCalledWith(account().id, undefined);
  });

  it("maps failures to stable error codes without leaking details", async () => {
    expect(errorCode(new SignedOutError())).toBe("signed_out");
    expect(errorCode(new ConnectError("cancelled"))).toBe("cancelled");
    expect(errorCode(new BackendError("network"))).toBe("offline");
    expect(errorCode(new BackendError("http", 409, "reauth_required"))).toBe("reauth_required");
    expect(errorCode(new BackendError("http", 500, "<script>"))).toBe("backend_error");
    expect(errorCode(new Error("secret internal detail"))).toBe("internal_error");
    const d = deps({ connectGoogle: vi.fn(async () => Promise.reject(new ConnectError("access_denied"))) });
    expect(await route({ type: "radar/connect-google" }, d)).toEqual({ ok: false, error: "access_denied" });
  });
});

describe("side panel runtime client", () => {
  it("returns validated worker responses", async () => {
    const send = vi.fn(async () => ({ ok: true, status: "not_ready" }));
    expect(await getBackendStatus(send)).toBe("not_ready");
    expect(send).toHaveBeenCalledWith({ type: "radar/get-backend-status" });
  });

  it.each([[{ ok: true, status: "pwned" }], [{ ok: true, status: "ready", extra: "<img src=x>" }], [undefined], ["ready"]])(
    "rejects malformed worker responses (%j)",
    async (bad) => {
      await expect(request({ type: "radar/get-backend-status" }, async () => bad)).rejects.toThrow("invalid_response");
      expect(await getBackendStatus(async () => bad)).toBe("offline");
    },
  );

  it("surfaces worker error codes as RuntimeError", async () => {
    await expect(getAccounts(async () => ({ ok: false, error: "signed_out" }))).rejects.toEqual(new RuntimeError("signed_out"));
    await expect(getAccounts(async () => ({ ok: true, accounts: [{ ...account(), id: "not-a-uuid" }] }))).rejects.toThrow(
      "invalid_response",
    );
  });
});
