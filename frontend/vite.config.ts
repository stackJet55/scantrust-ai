import { fileURLToPath } from "node:url";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";
import vercel from "./vercel.json" with { type: "json" };

// The browser calls /api on its own origin and Vite passes it on, so no CORS setup is needed.
const proxy = { "/api": process.env.API_PROXY_TARGET ?? "http://localhost:8000" };

// A page whose API is on another address must allow that address in its own security headers.
const sources = `connect-src 'self' ${process.env.VITE_API_BASE_URL ?? ""}`.trim();
const headers = Object.fromEntries(
  vercel.headers[0]!.headers.map((h) => [h.key, h.value.replace("connect-src 'self'", sources)]),
);

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: { alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } },
  server: { proxy },
  // The security headers allow fonts from this site only, not fonts built into the CSS.
  build: { assetsInlineLimit: (file) => (file.endsWith(".woff2") ? false : undefined) },
  // Preview sends the hosted security headers, so browser tests run under them.
  preview: { proxy, headers },
  test: {
    environment: "jsdom",
    include: ["tests/**/*.test.{ts,tsx}"],
    setupFiles: ["tests/setup.ts"],
    restoreMocks: true,
  },
});
