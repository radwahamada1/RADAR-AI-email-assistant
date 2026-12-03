import { createHash } from "node:crypto";

import { describe, expect, it } from "vitest";

import { DEV_EXTENSION_ID, DEV_EXTENSION_KEY, buildManifest, validateApiOrigin } from "../../src/manifest";

describe("buildManifest", () => {
  const manifest = buildManifest({ version: "0.1.0", apiOrigin: "https://api.radar.example", production: true });

  it("is Manifest V3 with a module service worker and side panel", () => {
    expect(manifest.manifest_version).toBe(3);
    expect(manifest.background).toEqual({ service_worker: "background.js", type: "module" });
    expect(manifest.side_panel.default_path).toBe("sidepanel.html");
  });

  it("requests only the minimal permissions", () => {
    expect([...manifest.permissions].sort()).toEqual(["alarms", "identity", "notifications", "sidePanel", "storage"]);
    expect(manifest.host_permissions).toEqual(["https://api.radar.example/*"]);
    expect(JSON.stringify(manifest)).not.toMatch(/<all_urls>|"tabs"|"scripting"|externally_connectable/);
  });

  it("has a strict CSP without unsafe sources", () => {
    const csp = manifest.content_security_policy.extension_pages;
    expect(csp).toContain("script-src 'self'");
    expect(csp).toContain("object-src 'none'");
    expect(csp).toContain("connect-src https://api.radar.example");
    expect(csp).not.toMatch(/unsafe-inline|unsafe-eval|\*/);
  });

  it("declares all required icon sizes", () => {
    expect(Object.keys(manifest.icons).sort()).toEqual(["128", "16", "32", "48"]);
  });
});

describe("fixed development extension ID", () => {
  it("dev builds carry the public key; Chrome derives the documented ID from it", () => {
    const dev = buildManifest({ version: "0.1.0", apiOrigin: "http://127.0.0.1:8000", production: false });
    expect("key" in dev && dev.key).toBe(DEV_EXTENSION_KEY);
    const hex = createHash("sha256").update(Buffer.from(DEV_EXTENSION_KEY, "base64")).digest("hex").slice(0, 32);
    const id = [...hex].map((c) => String.fromCharCode(97 + parseInt(c, 16))).join("");
    expect(id).toBe(DEV_EXTENSION_ID);
  });

  it("production builds leave the key out (the Web Store assigns the ID)", () => {
    const prod = buildManifest({ version: "0.1.0", apiOrigin: "https://api.radar.example", production: true });
    expect("key" in prod).toBe(false);
  });
});

describe("validateApiOrigin", () => {
  it("allows loopback http only in development", () => {
    expect(validateApiOrigin("http://127.0.0.1:8000", false)).toBe("http://127.0.0.1:8000");
    expect(() => validateApiOrigin("http://127.0.0.1:8000", true)).toThrow(/https/);
  });

  it.each(["http://api.radar.example", "https://api.radar.example/path", "https://a.example?x=1", "nonsense", ""])(
    "rejects %s",
    (origin) => {
      expect(() => validateApiOrigin(origin, false)).toThrow();
    },
  );
});
