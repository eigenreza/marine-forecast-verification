import react from "@vitejs/plugin-react";
import { existsSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vite";

// The built site is served from GitHub Pages with the data folder next to it,
// so every path is relative. In development the local published folder (made
// by the pipeline) is served as the public folder, so ./data/... resolves.
const LOCAL_SITE = fileURLToPath(new URL("../data/published/site", import.meta.url));

export default defineConfig(({ command }) => ({
  base: "./",
  plugins: [react()],
  build: { outDir: "dist", sourcemap: false, chunkSizeWarningLimit: 1400 },
  server: { port: 5173 },
  publicDir: command === "serve" && existsSync(LOCAL_SITE) ? LOCAL_SITE : "public",
}));
