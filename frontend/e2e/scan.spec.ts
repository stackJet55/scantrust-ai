import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

const showAddress = async (page: Page, url: string) => {
  await page.getByLabel("Or paste an address").fill(url);
  await page.getByRole("button", { name: "Show address" }).click();
};

const allowAll = async (page: Page) => {
  await page.getByRole("checkbox").first().waitFor();
  for (const box of await page.getByRole("checkbox").all()) await box.check();
};

/** Allow everything, including on each new site, until the report opens. */
const scanAllowingAll = async (page: Page, url: string) => {
  await showAddress(page, url);
  await expect(page.getByRole("heading", { name: "Choose who may be contacted" })).toBeVisible();
  await allowAll(page);
  await page.getByRole("button", { name: /^Analyze with \d/ }).click();
  const dialog = page.getByRole("dialog");
  const limits = page.getByRole("heading", { name: "Limits of this report" });
  await expect(dialog.or(limits)).toBeVisible();
  if (await dialog.isVisible()) {
    await allowAll(page);
    await dialog.getByRole("button", { name: /^Continue with \d/ }).click();
  }
  await expect(limits).toBeVisible();
};

const noProblems = async (page: Page) => {
  const { violations } = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"])
    .analyze();
  expect(violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target).join(", ")}`)).toEqual([]);
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(overflow).toBeLessThanOrEqual(0);
};

let consoleErrors: string[];
let outside: string[];
test.beforeEach(async ({ page }) => {
  consoleErrors = [];
  outside = [];
  page.on("console", (m) => m.type() === "error" && consoleErrors.push(m.text()));
  page.on("pageerror", (error) => consoleErrors.push(error.message));
  page.on("request", (r) => {
    if (new URL(r.url()).hostname !== "localhost") outside.push(r.url());
  });
  await page.goto("/");
});
test.afterEach(({ page }) => {
  expect(outside, "the browser must only talk to its own origin").toEqual([]);
  expect(page.context().pages()).toHaveLength(1);
});

const verdicts = [
  ["https://bit.ly/qr-demo", "Suspicious", "bit.ly leads to example.org"],
  ["https://bit.ly/confirmed", "High risk", "bit.ly leads to example.net"],
  ["https://www.example.com/", "No strong warning observed", "It stays on example.com"],
  ["https://www.example.com/loop-a", "Inconclusive", "leads to an end we could not confirm"],
] as const;
for (const [url, verdict, route] of verdicts) {
  test(`${verdict} is shown for ${url}`, async ({ page }) => {
    await scanAllowingAll(page, url);
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(verdict);
    await expect(page.getByText(route)).toBeVisible();
    await expect(page.locator("a")).toHaveCount(0);
    await noProblems(page);
    expect(consoleErrors).toEqual([]);
  });
}

test("a mixed image only lets the web code be chosen", async ({ page }) => {
  await page.locator("#qr-image").setInputFiles("e2e/fixtures/mixed-payment-and-web.png");
  await page.getByRole("button", { name: "Show address" }).click();
  await expect(page.getByRole("heading", { name: "Choose the code to check" })).toBeVisible();
  await expect(page.getByRole("radio", { name: /Payment, not analyzable/ })).toBeDisabled();
  await expect(page.getByRole("button", { name: "Analyze" })).toBeDisabled();
  await page.getByRole("radio", { name: /Web address/ }).check();
  await noProblems(page);
  await page.getByRole("button", { name: "Analyze without outside checks" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Inconclusive");
  await expect(page.getByText("Partial")).toBeVisible();
  await expect(page.getByText("Demo result.")).toHaveCount(0);
});

test("a new site pauses the scan, and saying no skips only those checks", async ({ page }) => {
  await showAddress(page, "https://bit.ly/qr-demo");
  await expect(page.getByRole("checkbox").first()).not.toBeChecked();
  await allowAll(page);
  await page.getByRole("button", { name: /^Analyze with \d/ }).dblclick();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toContainText("example.org");
  for (const box of await dialog.getByRole("checkbox").all()) await expect(box).not.toBeChecked();
  await page.keyboard.press("Escape");
  await expect(dialog).toBeVisible();
  await noProblems(page);
  await dialog.getByRole("button", { name: "Continue without these checks" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Inconclusive");
  await expect(page.getByText("You declined").first()).toBeVisible();
});

test("a double click never presses what appears next", async ({ page }) => {
  const started: string[] = [];
  page.on("request", (r) => {
    if (r.method() !== "GET") started.push(`${r.method()} ${new URL(r.url()).pathname}`);
  });
  await page.getByLabel("Or paste an address").fill("https://bit.ly/qr-demo");
  await page.getByRole("button", { name: "Show address" }).dblclick();
  await expect(page.getByRole("checkbox")).toHaveCount(6);
  for (const box of await page.getByRole("checkbox").all()) await expect(box).not.toBeChecked();
  await allowAll(page);
  await page.getByRole("button", { name: /^Analyze with \d/ }).dblclick();
  await expect(page.getByRole("dialog")).toBeVisible();
  expect(started).toEqual([
    "POST /api/v1/sessions",
    "POST /api/v1/preview/url",
    "POST /api/v1/investigations",
  ]);
});

test("stopping keeps what was found", async ({ page }) => {
  await showAddress(page, "https://bit.ly/qr-demo");
  await allowAll(page);
  await page.getByRole("button", { name: /^Analyze with \d/ }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Stop and show findings" }).click();
  await expect(page.getByText("Stopped early.")).toBeVisible();
});

test("bad input explains itself and recovers", async ({ page }) => {
  const problem = page.getByRole("alert");
  await showAddress(page, "tel:12345");
  await expect(problem).toContainText("Only http and https addresses");
  await page.locator("#qr-image").setInputFiles("e2e/fixtures/single-web.png");
  await page.getByRole("button", { name: "Show address" }).click();
  await expect(problem).toContainText("Use one at a time");
  await page.getByRole("button", { name: "Remove image" }).click();
  await noProblems(page);
  await page.locator("#qr-image").setInputFiles({
    name: "blank.png",
    mimeType: "image/png",
    buffer: Buffer.from(
      "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==",
      "base64",
    ),
  });
  await page.getByLabel("Or paste an address").fill("");
  await page.getByRole("button", { name: "Show address" }).click();
  await expect(problem).toBeVisible();
  // The failed image is gone, so a retry needs a fresh upload.
  await expect(page.getByText("Choose image")).toBeVisible();
  await showAddress(page, "https://www.example.com/");
  await expect(page.getByRole("heading", { name: "The address you entered" })).toBeVisible();
});

test("opening evidence makes no request, and clearing deletes the session", async ({ page }) => {
  await scanAllowingAll(page, "https://bit.ly/qr-demo");
  const calls: string[] = [];
  page.on("request", (r) => calls.push(`${r.method()} ${new URL(r.url()).pathname}`));
  await page.getByText("Show evidence").first().click();
  await expect(page.getByText("Reported as phishing").first()).toBeVisible();
  for (const summary of await page.locator("main summary").all()) await summary.click();
  await noProblems(page);
  expect(calls).toEqual([]);
  await page.getByRole("button", { name: "Clear and start a new scan" }).first().click();
  await expect(page.getByRole("heading", { level: 1 })).toContainText("See where a QR code leads");
  await expect(page.getByText("Suspicious")).toHaveCount(0);
  await expect.poll(() => calls).toContain("DELETE /api/v1/sessions/current");
});

test("refreshing deletes the session on the server", async ({ page, request }) => {
  const opened = page.waitForResponse((r) => r.url().endsWith("/api/v1/sessions"));
  await showAddress(page, "https://www.example.com/");
  const { token } = await (await opened).json();
  await expect(page.getByRole("heading", { name: "The address you entered" })).toBeVisible();
  await page.reload();
  await expect(page.getByLabel("Or paste an address")).toHaveValue("");
  await expect
    .poll(async () => {
      const response = await request.post("/api/v1/preview/url", {
        headers: { Authorization: `Bearer ${token}` },
        data: { url: "https://www.example.com/" },
      });
      return response.status();
    })
    .toBe(401);
  expect(await page.evaluate(() => localStorage.length + sessionStorage.length)).toBe(0);
});

test("the whole flow works from the keyboard", async ({ page, isMobile }) => {
  test.skip(isMobile, "needs a physical keyboard");
  await page.getByLabel("Or paste an address").focus();
  await page.keyboard.type("https://www.example.com/");
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { level: 1 })).toBeFocused();
  await expect(page.getByRole("heading", { name: "The address you entered" })).toBeVisible();
  await page.keyboard.press("Tab");
  await page.keyboard.press("Space");
  await expect(page.getByRole("checkbox").first()).toBeChecked();
  await page.getByRole("button", { name: "Analyze with 1 recipient allowed" }).focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Inconclusive");
  await expect(page.getByRole("heading", { level: 1 })).toBeFocused();
});

test("start page is accessible", async ({ page }) => {
  await expect(page.getByText("Demo mode")).toBeVisible();
  await page.getByText("See what works").click();
  await noProblems(page);
});
