import { defineConfig, devices } from "@playwright/test";

/** Without and with the optional planning model, and with the API on another origin. */
const PLAIN = { api: 8123, web: 4179 };
const MODEL = { api: 8124, web: 4180 };
const DIRECT = { api: 8125, web: 4181 };
const direct = { origin: `http://localhost:${DIRECT.api}`, folder: "dist-direct" };

const backend = ({ api }: typeof PLAIN, env = {}) => ({
  command: `uv run uvicorn app.main:create_app --factory --port ${api}`,
  cwd: "../backend",
  url: `http://localhost:${api}/api/v1/health`,
  env: { APP_ENV: "test", FIXTURE_SCENARIO: "tests/fixtures/scenarios/demo.json", ...env },
});

// Vite serves a project once at a time unless told otherwise.
const site = ({ api, web }: typeof PLAIN, { build = true, folder = "dist", apiOrigin = "" }) => ({
  command:
    (build ? `npx vite build --outDir ${folder} && ` : "") +
    `npm run preview -- --outDir ${folder} --port ${web} --strictPort --bypass-lock`,
  url: `http://localhost:${web}`,
  env: {
    // Without a backend behind it, a request to the page's own origin would fail.
    API_PROXY_TARGET: apiOrigin ? "http://localhost:9" : `http://localhost:${api}`,
    VITE_API_BASE_URL: apiOrigin,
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
    {
      name: "other-origin",
      use: { ...devices["Desktop Chrome"], baseURL: `http://localhost:${DIRECT.web}` },
      metadata: direct,
    },
  ],
  // Started one after another, so the second site can use the files the first one built.
  webServer: [
    backend(PLAIN),
    backend(MODEL, { GEMINI_ENABLED: "true" }),
    backend(DIRECT, { CORS_ORIGINS: `http://localhost:${DIRECT.web}` }),
    site(PLAIN, {}),
    site(MODEL, { build: false }),
    site(DIRECT, { folder: direct.folder, apiOrigin: direct.origin }),
  ],
});
