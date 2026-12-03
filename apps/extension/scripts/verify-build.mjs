// Verifies that a built extension directory is a valid, loadable MV3 extension.
//   node scripts/verify-build.mjs [dist] [--production]
// Runs automatically after `npm run build` (production) and `npm run build:dev`.
import { existsSync, readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative, resolve } from "node:path";

const args = process.argv.slice(2);
const production = args.includes("--production");
const dist = resolve(args.find((a) => !a.startsWith("--")) ?? "dist");

const errors = [];
const fail = (msg) => errors.push(msg);
const rel = (p) => relative(dist, p) || ".";

function walk(dir) {
  return readdirSync(dir).flatMap((name) => {
    const p = join(dir, name);
    return statSync(p).isDirectory() ? walk(p) : [p];
  });
}

function pngSize(file) {
  const buf = readFileSync(file);
  const signature = "89504e470d0a1a0a";
  if (buf.subarray(0, 8).toString("hex") !== signature) return null;
  return { width: buf.readUInt32BE(16), height: buf.readUInt32BE(20) };
}

function requireFile(path, what) {
  if (typeof path !== "string" || path.startsWith("/") || path.includes("..") || /^[a-z]+:/i.test(path)) {
    fail(`${what}: "${path}" must be a relative path inside the package`);
    return false;
  }
  if (!existsSync(join(dist, path))) {
    fail(`${what}: ${path} is missing from the build`);
    return false;
  }
  return true;
}

if (!existsSync(join(dist, "manifest.json"))) {
  console.error(`✗ ${dist}/manifest.json not found. Run the build first.`);
  process.exit(1);
}

let manifest;
try {
  manifest = JSON.parse(readFileSync(join(dist, "manifest.json"), "utf8"));
} catch (e) {
  console.error(`✗ manifest.json is not valid JSON: ${e.message}`);
  process.exit(1);
}

// --- manifest structure -------------------------------------------------------------------
if (manifest.manifest_version !== 3) fail("manifest_version must be 3");
for (const key of ["name", "version", "description"]) if (!manifest[key]) fail(`manifest.${key} is required`);
if (!/^\d+(\.\d+){0,3}$/.test(manifest.version ?? "")) fail(`version "${manifest.version}" is not a valid Chrome version`);
if ((manifest.description ?? "").length > 132) fail("description exceeds Chrome's 132-character limit");

if (manifest.background?.service_worker) {
  requireFile(manifest.background.service_worker, "background.service_worker");
  if (manifest.background.type !== "module") fail('background.type must be "module" (the worker uses ES imports)');
} else fail("background.service_worker is required");

if (manifest.side_panel?.default_path) requireFile(manifest.side_panel.default_path, "side_panel.default_path");
else fail("side_panel.default_path is required");

const REQUIRED_ICON_SIZES = ["16", "32", "48", "128"];
for (const size of REQUIRED_ICON_SIZES) {
  const path = manifest.icons?.[size];
  if (!path) {
    fail(`icons.${size} is required`);
    continue;
  }
  if (!requireFile(path, `icons.${size}`)) continue;
  const dims = pngSize(join(dist, path));
  if (!dims) fail(`icons.${size}: ${path} is not a PNG`);
  else if (dims.width !== Number(size) || dims.height !== Number(size)) {
    fail(`icons.${size}: ${path} is ${dims.width}x${dims.height}, expected ${size}x${size}`);
  }
}
for (const [size, path] of Object.entries(manifest.action?.default_icon ?? {})) {
  requireFile(path, `action.default_icon.${size}`);
}

// --- permissions: least privilege ---------------------------------------------------------
const ALLOWED_PERMISSIONS = new Set(["sidePanel", "storage", "identity", "alarms", "notifications"]);
for (const p of manifest.permissions ?? []) {
  if (!ALLOWED_PERMISSIONS.has(p)) fail(`permission "${p}" is not in the approved list (update SECURITY.md + this script)`);
}
const hosts = manifest.host_permissions ?? [];
if (hosts.length !== 1) fail(`expected exactly one host permission (the backend), got ${hosts.length}`);
for (const h of hosts) {
  if (/<all_urls>|\*:\/\/|^https?:\/\/\*/.test(h)) fail(`host permission "${h}" is too broad`);
  if (production && !h.startsWith("https://")) fail(`production host permission must be https: ${h}`);
}
for (const forbidden of ["externally_connectable", "web_accessible_resources", "content_scripts"]) {
  if (manifest[forbidden]) fail(`"${forbidden}" is not expected in this phase`);
}

// --- CSP ----------------------------------------------------------------------------------
const csp = manifest.content_security_policy?.extension_pages ?? "";
if (!csp.includes("script-src 'self'")) fail("CSP must include script-src 'self'");
if (/unsafe-eval|unsafe-inline|wasm-unsafe-eval|\shttps?:\/\/\*|\s\*[\s;]/.test(csp)) fail(`CSP is too permissive: ${csp}`);

// --- HTML entry points: every referenced asset is local and present -----------------------
for (const htmlFile of walk(dist).filter((f) => f.endsWith(".html"))) {
  const html = readFileSync(htmlFile, "utf8");
  if (/<script(?![^>]*\bsrc=)[^>]*>\s*\S/i.test(html)) fail(`${rel(htmlFile)}: inline <script> is blocked by MV3 CSP`);
  for (const [, attr, url] of html.matchAll(/\b(src|href)=["']([^"']+)["']/gi)) {
    if (/^(https?:)?\/\//i.test(url)) fail(`${rel(htmlFile)}: remote ${attr} "${url}" (MV3 forbids remote code)`);
    else if (!url.startsWith("data:") && !url.startsWith("#")) {
      const local = url.startsWith("/") ? url.slice(1) : url;
      if (!existsSync(join(dist, local))) fail(`${rel(htmlFile)}: ${attr} "${url}" is missing from the build`);
    }
  }
}

// --- JS bundles ---------------------------------------------------------------------------
const files = walk(dist);
for (const js of files.filter((f) => f.endsWith(".js"))) {
  const code = readFileSync(js, "utf8");
  if (/importScripts\(\s*["'`]https?:/.test(code) || /import\(\s*["'`]https?:/.test(code)) {
    fail(`${rel(js)}: loads remote code`);
  }
  if (production && code.includes("sourceMappingURL=")) fail(`${rel(js)}: production build contains a sourcemap reference`);
}
if (production && files.some((f) => f.endsWith(".map"))) fail("production build contains .map files");
if (files.some((f) => /(^|\/)\.env/.test(rel(f)))) fail("build contains a .env file");

// --- report -------------------------------------------------------------------------------
const totalKb = files.reduce((n, f) => n + statSync(f).size, 0) / 1024;
if (errors.length) {
  console.error(`✗ ${rel(dist) === "." ? dist : dist} is NOT a valid extension build:`);
  for (const e of errors) console.error(`  - ${e}`);
  process.exit(1);
}
console.log(
  `✓ Valid MV3 extension (${production ? "production" : "development"}): ${files.length} files, ${totalKb.toFixed(0)} KB\n` +
    `  ${manifest.name} ${manifest.version} · permissions: ${(manifest.permissions ?? []).join(", ")} · host: ${hosts.join(", ")}\n` +
    `  Load it via chrome://extensions → Developer mode → Load unpacked → ${dist}`,
);
