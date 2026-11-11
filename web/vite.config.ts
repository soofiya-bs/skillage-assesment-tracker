import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { fileURLToPath } from "node:url";

// Source lives in web/, the built app lands in public/ (served by the Python server and by Vercel).
// `npm run dev` proxies /api to the Python server on :8000 (start it with `python run.py`).
export default defineConfig({
  root: fileURLToPath(new URL(".", import.meta.url)),
  plugins: [react()],
  build: {
    outDir: fileURLToPath(new URL("../public", import.meta.url)),
    emptyOutDir: true,
    // The Content-Security-Policy forbids inline scripts: never inline JS into index.html.
    assetsInlineLimit: 0,
    modulePreload: { polyfill: false },
    sourcemap: false,
  },
  server: { port: 5173, proxy: { "/api": "http://127.0.0.1:8000" } },
});
