import { defineConfig, devices } from "@playwright/test";

/** The same built app in front of two backends: without and with the optional planning model. */
const PLAIN = { api: 8123, web: 4179 };
const MODEL = { api: 8124, web: 4180 };

const backend = ({ api }: typeof PLAIN, env = {}) => ({
  command: `uv run uvicorn app.main:create_app --factory --port ${api}`,
  cwd: "../backend",
  url: `http://localhost:${api}/api/v1/health`,
  env: { APP_ENV: "test", FIXTURE_SCENARIO: "tests/fixtures/scenarios/demo.json", ...env },
});

// Vite serves a project once at a time unless told otherwise.
const site = ({ api, web }: typeof PLAIN, before = "") => ({
  command: `${before}npm run preview -- --port ${web} --strictPort --bypass-lock`,
  url: `http://localhost:${web}`,
  env: {
    API_PROXY_TARGET: `http://localhost:${api}`,
    VITE_API_BASE_URL: "",
    // As if someone built the page on a machine that knows the backend's settings.
    DATABASE_URL: "only-for-the-backend",
    GEMINI_API_KEY: "only-for-the-backend",
    VIRUSTOTAL_API_KEY: "only-for-the-backend",
  },
});

/** Runs the built app against the real backend with simulated checks. */
export default defineConfig({
  testDir: "e2e",
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  retries: 0,
  timeout: 20_000,
  reporter: "list",
  use: {
    baseURL: `http://localhost:${PLAIN.web}`,
    trace: "retain-on-failure",
    // Colours are checked for contrast, which only makes sense once nothing moves or fades.
    contextOptions: { reducedMotion: "reduce" },
  },
  projects: [
    { name: "desktop", use: { ...devices["Desktop Chrome"] } },
    { name: "phone", use: { ...devices["Pixel 7"] } },
    {
      name: "with-model",
      use: { ...devices["Desktop Chrome"], baseURL: `http://localhost:${MODEL.web}` },
    },
  ],
  // Started one after another, so the second site can use the files the first one built.
  webServer: [
    backend(PLAIN),
    backend(MODEL, { GEMINI_ENABLED: "true" }),
    site(PLAIN, "npx vite build && "),
    site(MODEL),
  ],
});
