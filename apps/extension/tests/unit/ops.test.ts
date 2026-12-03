import { beforeEach, describe, expect, it, vi } from "vitest";

import { resetRefreshState, runOp } from "../../src/background/api";
import { saveSession } from "../../src/background/session";
import { validateIncoming } from "../../src/shared/messages";
import { jsonResponse, memoryAreas, USER } from "./fakes";

const EXT_ID = "abcdefghijklmnopabcdefghijklmnop";
const page = { id: EXT_ID, url: `chrome-extension://${EXT_ID}/sidepanel.html` };
const ID = "0190f0aa-0000-7000-8000-000000000001";

describe("radar/op messages", () => {
  it("accepts only allowlisted operation names from extension pages", () => {
    expect(validateIncoming({ type: "radar/op", op: "dashboard", input: {} }, page, EXT_ID).ok).toBe(true);
    expect(validateIncoming({ type: "radar/op", op: "deleteAllMail", input: {} }, page, EXT_ID)).toEqual({
      ok: false,
      reason: "invalid_payload",
    });
    const gmailTab = { id: EXT_ID, url: "https://mail.google.com/mail/u/0/", tab: {} };
    expect(validateIncoming({ type: "radar/op", op: "dashboard", input: {} }, gmailTab, EXT_ID)).toEqual({
      ok: false,
      reason: "sender_not_allowed",
    });
  });
});

describe("runOp", () => {
  beforeEach(() => resetRefreshState());

  async function setup(handler: (url: string, init?: RequestInit) => Response) {
    const areas = memoryAreas();
    await saveSession({ accessToken: "rdr_at_x", refreshToken: "rdr_rt_y", expiresIn: 900, user: USER }, areas);
    const fetchImpl = vi.fn(async (url: string, init?: RequestInit) => handler(url, init));
    return { areas, fetchImpl: fetchImpl as unknown as typeof fetch, raw: fetchImpl };
  }

  it("rejects invalid input before any request", async () => {
    const deps = await setup(() => jsonResponse(200, {}));
    await expect(runOp("emailDetail", { id: "../../admin" }, deps)).rejects.toThrow("invalid_request");
    await expect(runOp("updateTask", { id: ID, body: { status: "done", owner: "x" } }, deps)).rejects.toThrow("invalid_request");
    await expect(runOp("approveAction", { id: ID, body: { args_hash: "nothex" } }, deps)).rejects.toThrow("invalid_request");
    expect(deps.raw).not.toHaveBeenCalled();
  });

  it("maps to the fixed route, method and query, and validates the response", async () => {
    const deps = await setup((url, init) => {
      expect(init?.method).toBe("GET");
      expect(url).toBe("http://127.0.0.1:8000/api/v1/emails?limit=5&priority=critical&priority=high");
      return jsonResponse(200, { items: [], next_cursor: null, extra: "stripped" });
    });
    expect(await runOp("emails", { query: { limit: 5, priority: ["critical", "high"] } }, deps)).toEqual({ items: [], next_cursor: null });

    const bad = await setup(() => jsonResponse(200, { items: "nope" }));
    await expect(runOp("emails", { query: {} }, bad)).rejects.toThrow("invalid_response");
  });

  it("sends the approval hash in the body of the approve route", async () => {
    const hash = "c".repeat(64);
    const deps = await setup((url, init) => {
      expect(url).toBe(`http://127.0.0.1:8000/api/v1/actions/${ID}/approve`);
      expect(init?.method).toBe("POST");
      expect(JSON.parse(String(init?.body))).toEqual({ args_hash: hash });
      return jsonResponse(409, { code: "proposal_invalid" });
    });
    await expect(runOp("approveAction", { id: ID, body: { args_hash: hash } }, deps)).rejects.toThrow("proposal_invalid");
  });
});
