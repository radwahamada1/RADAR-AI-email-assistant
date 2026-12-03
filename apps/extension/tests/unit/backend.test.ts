import { describe, expect, it, vi } from "vitest";

import { BackendError, callBackend, getBackendStatus, ROUTES } from "../../src/background/backend";

const json = (status: number, body: unknown, headers: Record<string, string> = {}) =>
  vi.fn(async () => new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json", ...headers } }));

const READY = { status: "ready", checks: { database: true, migrations: true } };

describe("callBackend", () => {
  it("only calls allowlisted routes on the configured origin, without cookies or redirects", async () => {
    const fetchImpl = json(200, READY);
    await callBackend("healthReady", { fetchImpl });
    const [url, init] = fetchImpl.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe(`http://127.0.0.1:8000${ROUTES.healthReady.path}`);
    expect(init).toMatchObject({ method: "GET", credentials: "omit", redirect: "error", cache: "no-store" });
  });

  it("rejects oversized responses", async () => {
    const big = vi.fn(async () => new Response("x".repeat(600 * 1024), { status: 200 }));
    await expect(callBackend("healthReady", { fetchImpl: big })).rejects.toMatchObject({ code: "too_large" });
    const declared = json(200, READY, { "content-length": String(10 * 1024 * 1024) });
    await expect(callBackend("healthReady", { fetchImpl: declared })).rejects.toBeInstanceOf(BackendError);
  });

  it("rejects non-JSON bodies", async () => {
    const html = vi.fn(async () => new Response("<html>proxy login</html>", { status: 200 }));
    await expect(callBackend("healthReady", { fetchImpl: html })).rejects.toMatchObject({ code: "invalid_response" });
  });

  it("times out", async () => {
    const hang = vi.fn(
      (_url: RequestInfo | URL, init?: RequestInit) =>
        new Promise<Response>((_, reject) => init?.signal?.addEventListener("abort", () => reject(new Error("aborted")))),
    );
    await expect(callBackend("healthReady", { fetchImpl: hang as unknown as typeof fetch, timeoutMs: 20 })).rejects.toMatchObject({
      code: "timeout",
    });
  });
});

describe("getBackendStatus", () => {
  it.each([
    [json(200, READY), "ready"],
    [json(503, { status: "not_ready", checks: { database: true, migrations: false } }), "not_ready"],
    [json(200, { unexpected: true }), "offline"],
    [json(500, { detail: "boom" }), "offline"],
    [vi.fn(async () => Promise.reject(new TypeError("Failed to fetch"))), "offline"],
  ] as const)("maps responses to status (%#)", async (fetchImpl, expected) => {
    expect(await getBackendStatus(fetchImpl as unknown as typeof fetch)).toBe(expected);
  });
});
