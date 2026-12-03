/**
 * Loads the built, unpacked extension into Chromium (the same way "Load unpacked" does) and checks:
 *  - Chromium accepts the manifest with no manifest or runtime errors,
 *  - the MV3 service worker starts and configures the side panel,
 *  - the side panel page renders under the extension CSP,
 *  - side panel → service worker → backend communication works and is validated.
 *
 * Opening the panel next to a logged-in Gmail tab needs a real Google session and a real toolbar
 * click; that step is on the manual checklist in docs/DEVELOPMENT_GUIDE.md.
 */
import { expect, test, type Page } from "@playwright/test";

import { loadExtension, StubBackend, type LoadedExtension } from "./fixtures";
import { STUB_ORIGIN } from "./global-setup";

async function extensionErrors(ext: LoadedExtension): Promise<{ manifest: string[]; runtime: string[] }> {
  // Uses the same data as the "Errors" button on chrome://extensions. Chrome records extension
  // errors only in Developer mode, so turn it on and reload the extension to re-run its startup.
  type Err = { message: string };
  type Info = { id: string; manifestErrors: Err[]; runtimeErrors: Err[] };
  type DevPrivate = {
    updateProfileConfiguration(o: object): Promise<void>;
    reload(id: string, o: object): Promise<void>;
    getExtensionsInfo(o: object): Promise<Info[]>;
  };
  const page = await ext.context.newPage();
  await page.goto("chrome://extensions");
  const restarted = ext.context.waitForEvent("serviceworker");
  await page.evaluate(async (id) => {
    const dev = (chrome as unknown as { developerPrivate: DevPrivate }).developerPrivate;
    await dev.updateProfileConfiguration({ inDeveloperMode: true });
    await dev.reload(id, { failQuietly: true });
  }, ext.extensionId);
  ext.serviceWorker = await restarted;
  await page.waitForTimeout(1000); // let asynchronous startup errors surface
  const info = await page.evaluate(async (id) => {
    const dev = (chrome as unknown as { developerPrivate: DevPrivate }).developerPrivate;
    const me = (await dev.getExtensionsInfo({ includeDisabled: true, includeTerminated: true })).find((e) => e.id === id);
    return me ? { manifest: me.manifestErrors.map((e) => e.message), runtime: me.runtimeErrors.map((e) => e.message) } : null;
  }, ext.extensionId);
  await page.close();
  if (!info) throw new Error("extension not listed on chrome://extensions");
  return info;
}

async function openPanel(ext: LoadedExtension): Promise<{ page: Page; problems: string[] }> {
  const page = await ext.context.newPage();
  const problems: string[] = [];
  page.on("console", (msg) => msg.type() === "error" && problems.push(msg.text()));
  page.on("pageerror", (err) => problems.push(`${err.message}\n${err.stack ?? ""}`));
  await page.goto(`chrome-extension://${ext.extensionId}/sidepanel.html`);
  return { page, problems };
}

for (const variant of [
  { name: "production build", dist: "dist-e2e-prod" },
  { name: "development build", dist: "dist-e2e" },
]) {
  test.describe(variant.name, () => {
    let ext: LoadedExtension;

    test.beforeAll(async () => {
      ext = await loadExtension(variant.dist);
    });
    test.afterAll(async () => {
      await ext?.context.close();
    });

    test("loads with no manifest or runtime errors", async () => {
      expect(ext.serviceWorker.url()).toBe(`chrome-extension://${ext.extensionId}/background.js`);
      const manifest = await ext.serviceWorker.evaluate(() => chrome.runtime.getManifest());
      expect(manifest.manifest_version).toBe(3);
      expect(manifest.permissions).toEqual(["sidePanel", "storage", "identity", "alarms", "notifications"]);
      expect(await extensionErrors(ext)).toEqual({ manifest: [], runtime: [] });
    });

    test("toolbar icon is configured to open the side panel", async () => {
      const [behavior, options] = await ext.serviceWorker.evaluate(async () => [
        await chrome.sidePanel.getPanelBehavior(),
        await chrome.sidePanel.getOptions({}),
      ]);
      expect(behavior).toEqual({ openPanelOnActionClick: true });
      expect(options).toMatchObject({ enabled: true, path: "sidepanel.html" });
    });

    test("side panel renders with branding and navigation, without errors", async () => {
      const { page, problems } = await openPanel(ext);
      await expect(page.getByText("RADAR", { exact: true })).toBeVisible();
      const logo = page.locator('header img[src="/brand/radar-mark.svg"]');
      await expect(logo).toBeVisible();
      expect(await logo.evaluate((img: HTMLImageElement) => img.naturalWidth)).toBeGreaterThan(0);
      await page.getByRole("tab", { name: "Tasks" }).click();
      await expect(page.getByRole("tab", { name: "Tasks" })).toHaveAttribute("aria-selected", "true");
      await expect(page.getByRole("button", { name: "Connect Gmail" })).toBeVisible(); // signed out
      await expect(page.getByRole("status", { name: "Backend status" })).not.toHaveText(/Connecting/, { timeout: 10_000 });
      expect(problems.filter((p) => !/ERR_(CONNECTION_REFUSED|NAME_NOT_RESOLVED|TUNNEL)|Failed to fetch/.test(p))).toEqual([]);
      await page.close();
    });

    test("service worker rejects invalid messages", async () => {
      const { page } = await openPanel(ext);
      const results = await page.evaluate(async () => [
        await chrome.runtime.sendMessage({ type: "radar/get-status" }),
        await chrome.runtime.sendMessage({ type: "radar/delete-everything" }),
        await chrome.runtime.sendMessage({ type: "radar/get-backend-status", url: "https://evil.test" }),
      ]);
      expect(results).toEqual([
        { ok: true, version: "0.1.0" },
        { ok: false, error: "unknown_type" },
        { ok: false, error: "invalid_payload" },
      ]);
      await page.close();
    });
  });
}

test.describe("side panel ↔ service worker ↔ backend", () => {
  let ext: LoadedExtension;
  const backend = new StubBackend();

  test.beforeAll(async () => {
    await backend.start();
    ext = await loadExtension("dist-e2e");
  });
  test.afterAll(async () => {
    await ext?.context.close();
    await backend.stop();
  });

  test("status follows the backend: connected → starting → offline", async () => {
    backend.mode = "ready";
    const { page } = await openPanel(ext);
    await expect(page.getByRole("status", { name: "Backend status" })).toHaveText(/Connected/, { timeout: 10_000 });

    backend.mode = "not_ready";
    await page.reload();
    await expect(page.getByRole("status", { name: "Backend status" })).toHaveText(/Backend starting/, { timeout: 10_000 });

    await backend.stop();
    await page.reload();
    await expect(page.getByRole("status", { name: "Backend status" })).toHaveText(/Backend offline/, { timeout: 10_000 });
    await backend.start();
    await page.close();
  });

  test("only the service worker calls the backend, on the allowlisted path, without cookies", async () => {
    backend.mode = "ready";
    backend.requests = [];
    const { page } = await openPanel(ext);
    await expect(page.getByRole("status", { name: "Backend status" })).toHaveText(/Connected/, { timeout: 10_000 });
    expect(backend.requests.length).toBeGreaterThan(0);
    for (const r of backend.requests) {
      expect(r.path).toBe("/api/v1/health/ready");
      expect(r.cookie).toBeUndefined();
    }
    // The side panel page itself never fetches the backend.
    const pageFetches = await page.evaluate(
      (origin) => performance.getEntriesByType("resource").filter((e) => e.name.startsWith(origin)).length,
      STUB_ORIGIN,
    );
    expect(pageFetches).toBe(0);
    await page.close();
  });
});

test.describe("connect Gmail (fake Google consent)", () => {
  let ext: LoadedExtension;
  const backend = new StubBackend();

  test.beforeAll(async () => {
    await backend.start();
    ext = await loadExtension("dist-e2e");
  });
  test.afterAll(async () => {
    await ext?.context.close();
    await backend.stop();
  });

  test("connect → account and inbox → disconnect → sign out", async () => {
    test.setTimeout(90_000);
    backend.mode = "ready";
    backend.requests = [];
    const { page, problems } = await openPanel(ext);
    await page.getByRole("button", { name: "Connect Gmail" }).click();

    // launchWebAuthFlow ran, Chrome intercepted the chromiumapp.org redirect, tokens exchanged.
    await expect(page.getByText("ada@example.com")).toBeVisible({ timeout: 15_000 });
    await expect(page.getByText(/Up to date · 3 emails/)).toBeVisible();

    const start = backend.requests.find((r) => r.path === "/api/v1/auth/google/start");
    const redirect = JSON.parse(start?.body ?? "{}").redirect_uri as string;
    expect(redirect).toBe(`https://${ext.extensionId}.chromiumapp.org/`);
    const callback = backend.requests.find((r) => r.path === "/api/v1/auth/google/callback");
    expect(JSON.parse(callback?.body ?? "{}")).toEqual({
      code: "4/e2e-code",
      state: "e2e-state-0123456789-abcdefghij",
      redirect_uri: redirect,
    });

    // Tokens live in extension storage: access in session storage, refresh in local storage.
    const stored = await ext.serviceWorker.evaluate(async () => ({
      session: await chrome.storage.session.get(null),
      local: await chrome.storage.local.get(null),
    }));
    expect(JSON.stringify(stored.session)).toContain("rdr_at_e2e_access_token");
    expect(JSON.stringify(stored.session)).not.toContain("rdr_rt_");
    expect(JSON.stringify(stored.local)).toContain("rdr_rt_e2e_refresh_token");
    // The side panel page itself can read neither token directly from the backend responses:
    expect(backend.requests.filter((r) => r.path === "/api/v1/accounts").every((r) => r.auth?.startsWith("Bearer rdr_at_"))).toBe(true);

    // Today: deadline countdown from the dashboard.
    await expect(page.getByText("Confirm interview slot")).toBeVisible();

    await page.getByRole("tab", { name: "Inbox" }).click();
    await expect(page.getByRole("list", { name: "Email" }).getByRole("listitem")).toHaveCount(3);
    await expect(page.getByText("Northwind invites you to an interview on Tuesday.")).toBeVisible();

    // Detail: insight with evidence; untrusted body rendered as text only.
    await page.getByRole("button", { name: /Interview invitation/ }).click();
    await expect(page.getByText("“free Tuesday at 14:00”")).toBeVisible();
    await expect(page.getByText(/<script>alert\(1\)<\/script>/)).toBeVisible();
    expect(await page.locator("main script").count()).toBe(0);
    await page.getByRole("button", { name: "Back" }).click();

    // Assistant: a proposal is executed only after explicit approval, with its hash.
    await page.getByRole("tab", { name: "Assistant" }).click();
    await page.getByLabel("Message").fill("Reply to Priya that Tuesday works");
    await page.getByRole("button", { name: "Send" }).click();
    const card = page.getByRole("group", { name: "Draft reply awaiting approval" });
    await expect(card.getByText("Tuesday works for me.")).toBeVisible();
    expect(backend.requests.some((r) => r.path.endsWith("/approve"))).toBe(false);
    await card.getByRole("button", { name: "Approve & save draft" }).click();
    await expect(card.getByText(/Draft saved in Gmail/)).toBeVisible();
    expect(problems).toEqual([]);
    const approve = backend.requests.find((r) => r.path.endsWith("/approve"));
    expect(JSON.parse(approve?.body ?? "{}")).toEqual({ args_hash: "b".repeat(64) });

    await page.getByRole("button", { name: "Settings" }).click();
    await page.getByRole("button", { name: "Disconnect" }).click();
    await page.getByRole("alertdialog").getByRole("button", { name: "Disconnect" }).click();
    await expect(page.getByText("No account connected.")).toBeVisible();
    expect(backend.requests.some((r) => r.method === "DELETE" && r.path.startsWith("/api/v1/accounts/"))).toBe(true);

    await page.getByRole("button", { name: "Sign out of RADAR" }).click();
    await expect(page.getByRole("button", { name: "Connect Gmail" })).toBeVisible();
    const after = await ext.serviceWorker.evaluate(async () => ({
      session: await chrome.storage.session.get(null),
      local: await chrome.storage.local.get(null),
    }));
    expect(JSON.stringify(after)).not.toMatch(/rdr_(at|rt)_/);
    await page.close();
  });
});
