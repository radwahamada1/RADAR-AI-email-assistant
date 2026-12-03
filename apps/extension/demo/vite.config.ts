// Builds the screenshot demo (fictional data) into demo/dist. Not part of the extension build.
import { fileURLToPath } from "node:url";

import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

const here = fileURLToPath(new URL(".", import.meta.url));

export default defineConfig({
  root: here,
  base: "./",
  publicDir: fileURLToPath(new URL("../public", import.meta.url)),
  plugins: [react(), tailwindcss()],
  define: { __RADAR_API_ORIGIN__: JSON.stringify("http://127.0.0.1:8000") },
  build: { outDir: "dist", emptyOutDir: true, target: "chrome116", chunkSizeWarningLimit: 4000 },
  logLevel: "warn",
});
