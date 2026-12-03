import { beforeEach, describe, expect, it, vi } from "vitest";

import { authorizedCall, listAccounts, resetRefreshState, SignedOutError, signOut } from "../../src/background/api";
import { ConnectError, connectGoogle, parseRedirect, type IdentityApi } from "../../src/background/auth";
import { buildUrl, BackendError } from "../../src/background/backend";
import { getAccessToken, getRefreshToken, getUser, saveSession } from "../../src/background/session";
import { account, jsonResponse, memoryAreas, USER } from "./fakes";

const REDIRECT = "https://abcdefghijklmnopabcdefghijklmnop.chromiumapp.org/";
const STATE = "s".repeat(43);
const tokens = (n: number) => ({
  access_token: `rdr_at_access${n}`,
  refresh_token: `rdr_rt_refresh${n}`,
  token_type: "bearer",
  expires_in: 900,
  user: USER,
});

describe("parseRedirect", () => {
  it("extracts the code when host, path and state match", () => {
    expect(parseRedirect(`${REDIRECT}?code=4%2Fabc&state=${STATE}`, REDIRECT, STATE)).toBe("4/abc");
  });

  it.each([
    [`${REDIRECT}?code=x&state=other-state-value-xxxxxxxxxx`, "state_mismatch"],
    [`${REDIRECT}?code=x`, "state_mismatch"],
    [`https://evil.test/?code=x&state=${STATE}`, "invalid_redirect"],
    [`http://abcdefghijklmnopabcdefghijklmnop.chromiumapp.org/?code=x&state=${STATE}`, "invalid_redirect"],
    [`${REDIRECT}?error=access_denied&state=${STATE}`, "access_denied"],
    [`${REDIRECT}?state=${STATE}`, "invalid_redirect"],
    ["not a url", "invalid_redirect"],
  ])("rejects %s", (url, code) => {
    expect(() => parseRedirect(url, REDIRECT, STATE)).toThrow(new ConnectError(code as never));
  });
});

describe("connectGoogle", () => {
  function setup(opts: { authUrl?: string; result?: string | Error; callback?: Response } = {}) {
    const areas = memoryAreas();
    const fetchImpl = vi.fn(async (url: string, init?: RequestInit) => {
      if (url.endsWith("/auth/google/start")) {
        expect(JSON.parse(String(init?.body))).toEqual({ redirect_uri: REDIRECT, scope_profile: "base" });
        return jsonResponse(200, {
          authorization_url: opts.authUrl ?? `https://accounts.google.com/o/oauth2/v2/auth?state=${STATE}`,
          state: STATE,
        });
      }
      if (url.endsWith("/auth/google/callback")) return opts.callback ?? jsonResponse(200, tokens(1));
      throw new Error(`unexpected ${url}`);
    });
    const identity: IdentityApi = {
      getRedirectURL: () => REDIRECT,
      launchWebAuthFlow: vi.fn(async () => {
        if (opts.result instanceof Error) throw opts.result;
        return opts.result ?? `${REDIRECT}?code=4%2Fcode&state=${STATE}`;
      }),
    };
    return { areas, fetchImpl: fetchImpl as unknown as typeof fetch, identity, rawFetch: fetchImpl };
  }

  it("runs the flow and stores RADAR tokens (never Google tokens)", async () => {
    const s = setup();
    expect(await connectGoogle(s)).toEqual(USER);
    expect(s.identity.launchWebAuthFlow).toHaveBeenCalledWith({ url: expect.stringContaining("accounts.google.com"), interactive: true });
    const body = JSON.parse(String(s.rawFetch.mock.calls[1]?.[1]?.body));
    expect(body).toEqual({ code: "4/code", state: STATE, redirect_uri: REDIRECT });
    expect(await getAccessToken(s.areas)).toBe("rdr_at_access1");
    expect(await getRefreshToken(s.areas)).toBe("rdr_rt_refresh1");
    expect(JSON.stringify(s.areas.dump())).not.toMatch(/ya29|1\/\//);
  });

  it("refuses to open a consent URL on an unexpected host", async () => {
    const s = setup({ authUrl: "https://evil.test/phish" });
    await expect(connectGoogle(s)).rejects.toEqual(new ConnectError("backend_error"));
    expect(s.identity.launchWebAuthFlow).not.toHaveBeenCalled();
  });

  it("treats a closed window as cancelled", async () => {
    await expect(connectGoogle(setup({ result: new Error("The user did not approve access.") }))).rejects.toEqual(
      new ConnectError("cancelled"),
    );
  });

  it("rejects a redirect with a different state and never calls the backend callback", async () => {
    const s = setup({ result: `${REDIRECT}?code=x&state=${"t".repeat(43)}` });
    await expect(connectGoogle(s)).rejects.toEqual(new ConnectError("state_mismatch"));
    expect(s.rawFetch).toHaveBeenCalledTimes(1);
  });

  it.each([
    [502, "google_client_misconfigured", "google_client_misconfigured"],
    [400, "invalid_oauth_state", "invalid_oauth_state"],
    [502, "upstream_error", "upstream_error"],
    [429, "rate_limited", "rate_limited"],
    [500, "internal_error", "backend_error"], // unknown codes are not passed through
  ])("passes the backend's %i %s through as %s instead of a generic error", async (status, code, expected) => {
    const s = setup({ callback: jsonResponse(status, { code, reason: "invalid_client" }) });
    await expect(connectGoogle(s)).rejects.toEqual(new ConnectError(expected as never));
    expect(await getUser(s.areas)).toBeNull();
  });

  it("reports Google redirect errors other than access_denied as google_error", async () => {
    const s = setup({ result: `${REDIRECT}?error=admin_policy_enforced&state=${STATE}` });
    await expect(connectGoogle(s)).rejects.toEqual(new ConnectError("google_error"));
    expect(s.rawFetch).toHaveBeenCalledTimes(1); // no callback
  });

  it("reports an unexpected callback body as invalid_response", async () => {
    const s = setup({ callback: jsonResponse(200, { access_token: "nope" }) });
    await expect(connectGoogle(s)).rejects.toEqual(new ConnectError("invalid_response"));
  });

  it("reports missing Gmail permission", async () => {
    const s = setup({ callback: jsonResponse(403, { code: "scope_required" }) });
    await expect(connectGoogle(s)).rejects.toEqual(new ConnectError("scope_required"));
    expect(await getUser(s.areas)).toBeNull();
  });
});

describe("authorized backend calls", () => {
  beforeEach(() => resetRefreshState());

  it("uses the stored access token", async () => {
    const areas = memoryAreas();
    await saveSession({ accessToken: "rdr_at_a", refreshToken: "rdr_rt_r", expiresIn: 900, user: USER }, areas);
    const acct = account();
    const fetchImpl = vi.fn(async () => jsonResponse(200, { accounts: [acct] }));
    expect(await listAccounts({ areas, fetchImpl })).toEqual([acct]);
    expect((fetchImpl.mock.calls[0] as unknown as [string, RequestInit])[1].headers).toMatchObject({ Authorization: "Bearer rdr_at_a" });
  });

  it("refreshes once on 401 and retries, rotating stored tokens", async () => {
    const areas = memoryAreas();
    await saveSession({ accessToken: "rdr_at_old", refreshToken: "rdr_rt_old", expiresIn: 900, user: USER }, areas);
    const fetchImpl = vi.fn(async (url: string, init?: RequestInit) => {
      if (url.endsWith("/auth/refresh")) return jsonResponse(200, tokens(2));
      const auth = (init?.headers as Record<string, string>).Authorization;
      return auth === "Bearer rdr_at_access2" ? jsonResponse(200, { accounts: [] }) : jsonResponse(401, { code: "unauthenticated" });
    });
    // Three concurrent calls trigger exactly one refresh.
    await Promise.all([1, 2, 3].map(() => listAccounts({ areas, fetchImpl: fetchImpl as unknown as typeof fetch })));
    expect(fetchImpl.mock.calls.filter(([u]) => String(u).endsWith("/auth/refresh"))).toHaveLength(1);
    expect(await getRefreshToken(areas)).toBe("rdr_rt_refresh2");
  });

  it("refreshes proactively when the access token has expired", async () => {
    const areas = memoryAreas();
    await saveSession({ accessToken: "rdr_at_x", refreshToken: "rdr_rt_x", expiresIn: 10, user: USER }, areas);
    const fetchImpl = vi.fn(async (url: string) =>
      url.endsWith("/auth/refresh") ? jsonResponse(200, tokens(3)) : jsonResponse(200, { accounts: [] }),
    );
    await listAccounts({ areas, fetchImpl: fetchImpl as unknown as typeof fetch });
    expect(String(fetchImpl.mock.calls[0]?.[0])).toMatch(/auth\/refresh$/);
  });

  it("signs out locally when the refresh token is rejected", async () => {
    const areas = memoryAreas();
    await saveSession({ accessToken: "rdr_at_x", refreshToken: "rdr_rt_x", expiresIn: 900, user: USER }, areas);
    const fetchImpl = vi.fn(async (url: string) =>
      jsonResponse(401, { code: "unauthenticated", path: url }),
    ) as unknown as typeof fetch;
    await expect(authorizedCall("accounts", {}, { areas, fetchImpl })).rejects.toBeInstanceOf(SignedOutError);
    expect(await getUser(areas)).toBeNull();
    expect(await getRefreshToken(areas)).toBeNull();
  });

  it("signOut clears local tokens even if the backend is unreachable", async () => {
    const areas = memoryAreas();
    await saveSession({ accessToken: "rdr_at_x", refreshToken: "rdr_rt_x", expiresIn: 900, user: USER }, areas);
    const fetchImpl = vi.fn(async () => Promise.reject(new TypeError("Failed to fetch"))) as unknown as typeof fetch;
    await signOut({ areas, fetchImpl });
    expect(await getAccessToken(areas)).toBeNull();
  });
});

describe("buildUrl", () => {
  it("fills validated path parameters", () => {
    expect(buildUrl("accountDelete", { params: { id: account().id } })).toBe(`http://127.0.0.1:8000/api/v1/accounts/${account().id}`);
  });

  it.each(["../../admin", "x/y", "", "0190f0aa-0000-7000-8000-0000000000a1?drop=1"])("rejects unsafe path parameter %j", (id) => {
    expect(() => buildUrl("accountDelete", { params: { id } })).toThrow(BackendError);
  });

  it("encodes query parameters", () => {
    expect(buildUrl("emails", { query: { cursor: "a&b=c", limit: 25, unread: undefined } })).toBe(
      "http://127.0.0.1:8000/api/v1/emails?cursor=a%26b%3Dc&limit=25",
    );
  });
});
