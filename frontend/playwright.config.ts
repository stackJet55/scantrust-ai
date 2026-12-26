import { defineConfig, devices } from "@playwright/test";

const API = 8123;
const WEB = 4179;

/** Runs the built app against the real backend with simulated checks. */
export default defineConfig({
  testDir: "e2e",
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  retries: 0,
  timeout: 20_000,
  reporter: "list",
  use: { baseURL: `http://localhost:${WEB}`, trace: "retain-on-failure" },
  projects: [
    { name: "desktop", use: { ...devices["Desktop Chrome"] } },
    { name: "phone", use: { ...devices["Pixel 7"] } },
  ],
  webServer: [
    {
      command: `uv run uvicorn app.main:create_app --factory --port ${API}`,
      cwd: "../backend",
      url: `http://localhost:${API}/api/v1/health`,
      env: { APP_ENV: "test", FIXTURE_SCENARIO: "tests/fixtures/scenarios/demo.json" },
    },
    {
      command: `npx vite build && npm run preview -- --port ${WEB} --strictPort`,
      url: `http://localhost:${WEB}`,
      env: { API_PROXY_TARGET: `http://localhost:${API}`, VITE_API_BASE_URL: "" },
    },
  ],
});
