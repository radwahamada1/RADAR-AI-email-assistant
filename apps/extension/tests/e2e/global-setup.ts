/**
 * Builds the two extension variants exercised by the e2e suite:
 *  - dist-e2e/       development build pointed at a local stub backend (STUB_ORIGIN)
 *  - dist-e2e-prod/  production build (https origin, no sourcemaps), as shipped
 * Each build is checked by scripts/verify-build.mjs before any test runs.
 */
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";

export const STUB_PORT = 18765;
export const STUB_ORIGIN = `http://127.0.0.1:${STUB_PORT}`;
export const PROD_ORIGIN = "https://api.radar.example";

const root = fileURLToPath(new URL("../..", import.meta.url));

function run(args: string[], env: Record<string, string>) {
  execFileSync(process.execPath, args, { cwd: root, env: { ...process.env, ...env }, stdio: "inherit" });
}

export default function globalSetup() {
  const vite = "node_modules/vite/bin/vite.js";
  run([vite, "build", "--mode", "development", "--outDir", "dist-e2e", "--logLevel", "warn"], {
    VITE_RADAR_API_ORIGIN: STUB_ORIGIN,
  });
  run(["scripts/verify-build.mjs", "dist-e2e"], {});
  run([vite, "build", "--mode", "production", "--outDir", "dist-e2e-prod", "--logLevel", "warn"], {
    VITE_RADAR_API_ORIGIN: PROD_ORIGIN,
  });
  run(["scripts/verify-build.mjs", "dist-e2e-prod", "--production"], {});
}
