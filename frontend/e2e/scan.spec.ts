import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { crc32 } from "node:zlib";
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type APIRequestContext, type Page } from "@playwright/test";

const withModel = () => test.info().project.name === "with-model";
/** Set only where the API has an origin of its own. */
const elsewhere = () => test.info().project.metadata as { origin?: string; folder?: string };

const showAddress = async (page: Page, url: string) => {
  await page.getByLabel("Or paste an address").fill(url);
  await page.getByRole("button", { name: "Show address" }).click();
};

const allowAll = async (page: Page) => {
  await page.getByRole("checkbox").first().waitFor();
  for (const box of await page.getByRole("checkbox").all()) await box.check();
};

/** Allow everything, including on each new site, until the report opens. */
const analyzeAllowingAll = async (page: Page) => {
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

const scanAllowingAll = async (page: Page, url: string) => {
  await showAddress(page, url);
  await analyzeAllowingAll(page);
};

/** The same picture in a valid PNG file of exactly this size, filled up with metadata. */
const grown = (path: string, size: number) => {
  const png = readFileSync(path);
  const chunk = Buffer.alloc(size - png.length);
  chunk.writeUInt32BE(chunk.length - 12);
  chunk.write("teXt", 4);
  chunk.writeUInt32BE(crc32(chunk.subarray(4, -4)), chunk.length - 4);
  return Buffer.concat([png.subarray(0, -12), chunk, png.subarray(-12)]);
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
test.beforeEach(async ({ page, baseURL }) => {
  consoleErrors = [];
  outside = [];
  page.on("console", (m) => m.type() === "error" && consoleErrors.push(m.text()));
  page.on("pageerror", (error) => consoleErrors.push(error.message));
  page.on("request", (r) => {
    const { origin, pathname } = new URL(r.url());
    const api = pathname.startsWith("/api/") && elsewhere().origin;
    if (origin !== (api || baseURL)) outside.push(r.url());
  });
  await page.goto("/");
});
test.afterEach(({ page }) => {
  expect(outside, "the browser must only talk to its page and its API").toEqual([]);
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

test("a QR image of exactly 10 MiB leads to a report, and one byte more is refused", async ({
  page,
}) => {
  const choose = (size: number) =>
    page.locator("#qr-image").setInputFiles({
      name: "large.png",
      mimeType: "image/png",
      buffer: grown("e2e/fixtures/single-web.png", size),
    });
  await choose(10_485_761);
  await expect(page.getByRole("alert")).toContainText("larger than 10 MiB");
  await choose(10_485_760);
  const upload = page.waitForRequest((r) => r.url().endsWith("/preview/image"));
  await page.getByRole("button", { name: "Show address" }).click();
  expect(Number(await (await upload).headerValue("content-length"))).toBeGreaterThan(10_485_760);
  await expect(page.getByRole("heading", { name: "This code points to" })).toBeVisible();
  await analyzeAllowingAll(page);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("No strong warning observed");
});

test("one of several codes can be scanned to the end", async ({ page }) => {
  await page.locator("#qr-image").setInputFiles("e2e/fixtures/mixed-payment-and-web.png");
  await page.getByRole("button", { name: "Show address" }).click();
  await page.getByRole("radio", { name: /Web address/ }).check();
  await analyzeAllowingAll(page);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Suspicious");
});

test("the report shows what the model suggested, and scans end the same without it", async ({
  page,
}) => {
  test.skip(!withModel(), "needs the model");
  const panel = (title: RegExp) => page.locator("details").filter({ hasText: title });
  const steps = panel(/^Every step taken/);
  const outcome = async () => ({
    verdict: await page.getByRole("heading", { level: 1 }).innerText(),
    signs: await panel(/^All 15 warning signs/).textContent(),
  });
  await scanAllowingAll(page, "https://bit.ly/qr-demo");
  await steps.locator("summary").click();
  await expect(steps).toContainText("AI planning by Simulated Gemini: Done");
  await expect(steps).toContainText("Suggested 2 checks to run next.");
  await expect(steps).toContainText("because the link redirected there");
  const suggested = await outcome();

  await page.getByRole("button", { name: "Clear and start a new scan" }).first().click();
  await showAddress(page, "https://bit.ly/qr-demo");
  await allowAll(page);
  await page.getByRole("checkbox", { name: "Simulated Gemini" }).uncheck();
  await page.getByRole("button", { name: "Analyze with 6 recipients allowed" }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toBeVisible();
  await expect(dialog.getByRole("checkbox", { name: "Simulated Gemini" })).toHaveCount(0);
  await allowAll(page);
  await dialog.getByRole("button", { name: /^Continue with \d/ }).click();
  await steps.locator("summary").click();
  await expect(steps).not.toContainText("AI planning");
  expect(await outcome()).toEqual(suggested);
});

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
  await expect(page.getByRole("checkbox")).toHaveCount(withModel() ? 7 : 6);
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

/** Opens a session, and returns a check that the server no longer knows it. */
const opensSession = async (page: Page, request: APIRequestContext) => {
  const opened = page.waitForResponse((r) => r.url().endsWith("/api/v1/sessions"));
  await showAddress(page, "https://www.example.com/");
  const { token } = await (await opened).json();
  await expect(page.getByRole("heading", { name: "The address you entered" })).toBeVisible();
  const preview = `${elsewhere().origin ?? ""}/api/v1/preview/url`;
  const use = () =>
    request.post(preview, {
      headers: { Authorization: `Bearer ${token}` },
      data: { url: "https://www.example.com/" },
    });
  return () => expect.poll(async () => (await use()).status()).toBe(401);
};

test("refreshing deletes the session on the server", async ({ page, request }) => {
  const isGone = await opensSession(page, request);
  await page.reload();
  await expect(page.getByLabel("Or paste an address")).toHaveValue("");
  await isGone();
  expect(await page.evaluate(() => localStorage.length + sessionStorage.length)).toBe(0);
});

test("closing the tab deletes the session on the server", async ({ page, context, request }) => {
  await context.newPage(); // the browser stays open
  const isGone = await opensSession(page, request);
  await page.close({ runBeforeUnload: true });
  await isGone();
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

test("a page on an address that was not reviewed gets no answers", async ({ page, baseURL }) => {
  test.skip(!elsewhere().origin, "needs the API on another origin");
  await page.goto(baseURL!.replace("localhost", "other.localhost"));
  outside = [];
  await showAddress(page, "https://www.example.com/");
  await expect(page.locator("#input-problem")).toContainText("can't be reached");
  expect(consoleErrors.join()).toContain("blocked by CORS policy");
});

test("no backend setting is built into the page", () => {
  const folder = elsewhere().folder ?? "dist";
  const files = readdirSync(folder, { recursive: true, withFileTypes: true });
  const built = files.filter((file) => file.isFile());
  expect(built.length).toBeGreaterThan(3);
  for (const file of built)
    expect(readFileSync(join(file.parentPath, file.name)).includes("only-for-the-backend")).toBe(
      false,
    );
});
