/**
 * Builds manifest.json at build time (see vite.config.ts) so the backend origin is injected per
 * environment instead of being hard-coded.
 *
 * Least privilege: only permissions used by shipped code are requested. `identity` (Phase 2) runs
 * the Google consent flow via launchWebAuthFlow; `alarms` and `notifications` (Phase 7) show
 * reminders. No content script or host access to Gmail pages is requested. Each addition must be justified in docs/SECURITY.md.
 */

/**
 * Public key of RADAR's development builds. With it, every unpacked copy of the extension gets
 * the same ID, so the Google OAuth redirect URI (https://<id>.chromiumapp.org/) is the same on
 * every machine and `radar install` can fill it in. It is a public key, not a secret. Production
 * (Chrome Web Store) builds leave it out; the store assigns the ID.
 */
export const DEV_EXTENSION_KEY =
  "MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEAiWxN2voWA39kkoL0bEjZ73X5ZMsOilLnuxqd4vxBI40y4fHeeXqVTb32YSfWUFVVUQLasSJG0CrLVyTbm6qC9emWF7GxbMYvY4HY9wiaIP/nVAC8eRgTosNaWDlH2XEE+Dl2znq74UsIkIyHekjqI4uKKt6V0PXtt2FOqyqQpsH6O6b6QBorhezlJvVkfVir9SuoViiPLmWhtdMJbjSl45XcQ+WVGY2FTSgz4sd8uJxW6E3f2D26IU953A1Btz+LkGieSOnY2IMKOcxnmnmwBaQiHQQstdIo23KQNJZJyOG9LLEdkU6V/jB1fZ15OfISxbB3Cqy7Ss7SyW/+vV/TzQIDAQAB";
export const DEV_EXTENSION_ID = "kdagkpnjbjebbpbeigkbdmeblncbpihn";

export interface ManifestOptions {
  version: string;
  apiOrigin: string;
  production: boolean;
}

export function validateApiOrigin(apiOrigin: string, production: boolean): string {
  if (!apiOrigin) {
    throw new Error("VITE_RADAR_API_ORIGIN is required (production builds have no default)");
  }
  let url: URL;
  try {
    url = new URL(apiOrigin);
  } catch {
    throw new Error(`Invalid VITE_RADAR_API_ORIGIN: ${apiOrigin}`);
  }
  if (url.pathname !== "/" || url.search || url.hash) {
    throw new Error("VITE_RADAR_API_ORIGIN must be an origin without path, query or hash");
  }
  const isLoopback = url.hostname === "127.0.0.1" || url.hostname === "localhost";
  if (url.protocol !== "https:" && !(url.protocol === "http:" && isLoopback && !production)) {
    throw new Error("VITE_RADAR_API_ORIGIN must use https (http allowed only for loopback in development)");
  }
  return url.origin;
}

export function buildManifest({ version, apiOrigin, production }: ManifestOptions) {
  const origin = validateApiOrigin(apiOrigin, production);
  const csp = [
    "script-src 'self'",
    "object-src 'none'",
    "base-uri 'none'",
    "form-action 'none'",
    "img-src 'self' data:",
    "font-src 'self'",
    "style-src 'self'",
    `connect-src ${origin}`,
  ].join("; ");

  return {
    manifest_version: 3,
    name: "RADAR",
    short_name: "RADAR",
    description: "Your Inbox. Understood. Under Control.",
    version,
    minimum_chrome_version: "116",
    icons: {
      "16": "icons/icon-16.png",
      "32": "icons/icon-32.png",
      "48": "icons/icon-48.png",
      "128": "icons/icon-128.png",
    },
    action: {
      default_title: "Open RADAR",
      default_icon: {
        "16": "icons/icon-16.png",
        "32": "icons/icon-32.png",
      },
    },
    side_panel: { default_path: "sidepanel.html" },
    background: { service_worker: "background.js", type: "module" },
    // identity: chrome.identity.launchWebAuthFlow for "Connect Gmail" (Phase 2).
    // alarms + notifications: periodic deadline/interview reminders (Phase 7).
    permissions: ["sidePanel", "storage", "identity", "alarms", "notifications"],
    host_permissions: [`${origin}/*`],
    content_security_policy: { extension_pages: csp },
    ...(production ? {} : { key: DEV_EXTENSION_KEY }),
  } as const;
}
