/// <reference types="vitest/config" />
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { fileURLToPath } from "node:url";

import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig, loadEnv, type Plugin } from "vite";

import { buildManifest } from "./src/manifest";

const root = fileURLToPath(new URL(".", import.meta.url));
const pkg = JSON.parse(readFileSync(fileURLToPath(new URL("package.json", import.meta.url)), "utf8")) as { version: string };

function manifestPlugin(apiOrigin: string, production: boolean): Plugin {
  return {
    name: "radar-manifest",
    generateBundle() {
      const manifest = buildManifest({ version: pkg.version, apiOrigin, production });
      this.emitFile({ type: "asset", fileName: "manifest.json", source: JSON.stringify(manifest, null, 2) });
    },
  };
}

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, resolve(root, "../.."), "VITE_");
  const production = mode === "production";
  const apiOrigin = env.VITE_RADAR_API_ORIGIN ?? (production ? "" : "http://127.0.0.1:8000");

  return {
    plugins: [react(), tailwindcss(), manifestPlugin(apiOrigin, production)],
    define: {
      __RADAR_API_ORIGIN__: JSON.stringify(apiOrigin),
    },
    build: {
      outDir: "dist",
      emptyOutDir: true,
      target: "chrome116",
      sourcemap: production ? false : "inline",
      // MV3 forbids remote code; everything is bundled locally.
      modulePreload: false,
      rollupOptions: {
        input: {
          sidepanel: resolve(root, "sidepanel.html"),
          background: resolve(root, "src/background/index.ts"),
        },
        output: {
          // The service worker path is fixed by the manifest.
          entryFileNames: (chunk) => (chunk.name === "background" ? "background.js" : "assets/[name]-[hash].js"),
        },
      },
    },
    test: {
      environment: "jsdom",
      include: ["tests/unit/**/*.test.{ts,tsx}"],
      setupFiles: ["tests/setup.ts"],
      restoreMocks: true,
    },
  };
});
