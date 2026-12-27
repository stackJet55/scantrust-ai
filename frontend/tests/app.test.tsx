import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test, vi } from "vitest";
import { examples, failure, fakeBackend, type Reply } from "./backend";
import { App } from "@/App";

const ID = examples.awaiting.investigation_id;
const PREVIEW = "POST /preview/url";
const START = "POST /investigations";
const STATUS = `GET /investigations/${ID}`;
const REPORT = `GET /investigations/${ID}/report`;

const started: Reply = {
  status: 202,
  body: { investigation_id: ID, status: "queued", status_path: "" },
};
const running = { ...examples.awaiting, status: "running" as const, pending_consent: null };
const done = { ...running, status: "completed" as const, revision: 99, report_available: true };
const happy = () => ({
  [PREVIEW]: { body: examples.preview },
  [START]: started,
  [STATUS]: { body: done },
  [REPORT]: { body: examples.suspicious },
});

async function toPreview(user = userEvent.setup()) {
  render(<App />);
  await user.type(screen.getByLabelText("Or paste an address"), "https://bit.ly/qr-demo");
  await user.click(screen.getByRole("button", { name: "Show address" }));
  await screen.findByRole("heading", { name: "The address you entered" });
  return user;
}

describe("input", () => {
  test("two inputs are refused before any request", async () => {
    const backend = fakeBackend({});
    const user = userEvent.setup();
    render(<App />);
    await user.upload(
      screen.getByLabelText(/Choose image/),
      new File(["x"], "code.png", { type: "image/png" }),
    );
    await user.type(screen.getByLabelText("Or paste an address"), "https://example.com");
    await user.click(screen.getByRole("button", { name: "Show address" }));
    expect(screen.getByRole("alert")).toHaveTextContent("Use one at a time");
    expect(backend.calls.filter((c) => c.path !== "/health")).toEqual([]);
  });

  test("an image over 10 MiB is refused, and one of exactly 10 MiB is accepted", async () => {
    fakeBackend({});
    const user = userEvent.setup();
    render(<App />);
    const image = (bytes: number) => {
      const file = new File(["x"], "code.png", { type: "image/png" });
      Object.defineProperty(file, "size", { value: bytes });
      return file;
    };
    await user.upload(screen.getByLabelText(/Choose image/), image(10 * 1024 * 1024 + 1));
    expect(screen.getByRole("alert")).toHaveTextContent("larger than 10 MiB");
    await user.upload(screen.getByLabelText(/Choose image/), image(10 * 1024 * 1024));
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.getByText("code.png")).toBeInTheDocument();
  });

  test.each([
    [6_200_000, "too large for this server"],
    [50_000, "Check your connection"],
  ])("an upload of %i bytes that gets no answer says why", async (bytes, message) => {
    fakeBackend({ "POST /preview/image": "offline" });
    const user = userEvent.setup();
    render(<App />);
    const file = new File(["x"], "code.png", { type: "image/png" });
    Object.defineProperty(file, "size", { value: bytes });
    await user.upload(screen.getByLabelText(/Choose image/), file);
    await user.click(screen.getByRole("button", { name: "Show address" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(message);
  });

  test("an unreadable image must be uploaded again", async () => {
    fakeBackend({ "POST /preview/image": failure(422, "no_qr_found", "No readable QR code.") });
    const user = userEvent.setup();
    render(<App />);
    await user.upload(
      screen.getByLabelText(/Choose image/),
      new File(["x"], "blur.png", { type: "image/png" }),
    );
    await user.click(screen.getByRole("button", { name: "Show address" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("No readable QR code.");
    await waitFor(() => expect(screen.queryByText("blur.png")).not.toBeInTheDocument());
  });

  test("an expired session is replaced once, without bothering the user", async () => {
    const backend = fakeBackend({
      [PREVIEW]: [
        failure(422, "missing_scheme", "Enter a full address."),
        failure(401, "invalid_session"),
        { body: examples.preview },
      ],
    });
    const user = userEvent.setup();
    render(<App />);
    await user.type(screen.getByLabelText("Or paste an address"), "bit.ly/qr-demo");
    await user.click(screen.getByRole("button", { name: "Show address" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Enter a full address.");
    await user.click(screen.getByRole("button", { name: "Show address" }));
    await screen.findByRole("heading", { name: "The address you entered" });
    expect(backend.calls.filter((c) => c.path === "/preview/url").map((c) => c.token)).toEqual([
      "Bearer token-1",
      "Bearer token-1",
      "Bearer token-2",
    ]);
  });
});

describe("permissions", () => {
  test("everything starts off and only the ticked recipients are granted", async () => {
    const backend = fakeBackend(happy());
    const user = await toPreview();
    const boxes = screen.getAllByRole("checkbox");
    expect(boxes).toHaveLength(6);
    boxes.forEach((box) => expect(box).not.toBeChecked());
    await user.click(screen.getByRole("checkbox", { name: "Simulated source B" }));
    await user.click(screen.getByRole("button", { name: "Analyze with 1 recipient allowed" }));
    await screen.findByRole("heading", { name: "Suspicious" });
    const option = examples.preview.candidates[0]!.disclosures.find(
      (o) => o.provider_name === "Simulated source B",
    )!;
    expect(backend.calls.find((c) => c.path === "/investigations")!.body).toMatchObject({
      grants: [{ disclosure_id: option.disclosure_id, decision: "allow" }],
    });
  });

  test("the needed recipients that are off are named, and one source per kind is enough", async () => {
    fakeBackend(happy());
    const user = await toPreview();
    const warning = () => screen.queryByText(/normally be Inconclusive/);
    const options = examples.preview.candidates[0]!.disclosures.filter((o) => o.essential);
    options.forEach((o) => expect(warning()).toHaveTextContent(o.provider_name));
    expect(warning()).toHaveTextContent(
      "source A or Simulated reseller of source A or Simulated source B",
    );
    expect(screen.getByRole("button", { name: "Analyze without outside checks" })).toBeEnabled();
    await user.click(screen.getByRole("checkbox", { name: "Simulated source B" }));
    expect(warning()).not.toHaveTextContent("Simulated source");
    for (const { check, provider_name } of options)
      if (check !== "reputation")
        await user.click(screen.getByRole("checkbox", { name: provider_name }));
    expect(warning()).not.toBeInTheDocument();
  });

  test("a lost reply is retried with the same key; new choices get a new key", async () => {
    const backend = fakeBackend({ ...happy(), [START]: ["offline", "offline", started] });
    const user = await toPreview();
    const analyze = () => screen.getByRole("button", { name: /^Analyze/ });
    await user.click(analyze());
    expect(await screen.findByRole("alert")).toHaveTextContent("can't be reached");
    await user.click(analyze());
    await screen.findByRole("alert");
    await user.click(screen.getAllByRole("checkbox")[0]!);
    await user.click(analyze());
    await screen.findByRole("heading", { name: "Suspicious" });
    const keys = backend.calls
      .filter((c) => c.path === "/investigations")
      .map((c) => (c.body as { idempotency_key: string }).idempotency_key);
    expect(keys).toHaveLength(3);
    expect(keys[0]).toBe(keys[1]);
    expect(keys[2]).not.toBe(keys[0]);
  });

  test("two fast clicks send one start request", async () => {
    const backend = fakeBackend(happy());
    await toPreview();
    const button = screen.getByRole("button", { name: /^Analyze/ });
    act(() => {
      button.click();
      button.click();
    });
    await screen.findByRole("heading", { name: "Suspicious" });
    expect(backend.count(START)).toBe(1);
  });

  test("a pause is answered with an explicit decision for every option", async () => {
    const consent = `POST /investigations/${ID}/consent`;
    const backend = fakeBackend({
      ...happy(),
      [STATUS]: [{ body: examples.awaiting }, { body: done }],
      [consent]: { body: { ...running, revision: examples.awaiting.revision + 1 } },
    });
    const user = await toPreview();
    await user.click(screen.getByRole("button", { name: /^Analyze/ }));
    const dialog = await screen.findByRole("dialog");
    const boxes = within(dialog).getAllByRole("checkbox");
    boxes.forEach((box) => expect(box).not.toBeChecked());
    await user.click(boxes[0]!);
    await user.click(within(dialog).getByRole("button", { name: /^Continue with 1/ }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    const pending = examples.awaiting.pending_consent!;
    expect(backend.calls.find((c) => c.path.endsWith("/consent"))!.body).toEqual({
      request_id: pending.request_id,
      revision: examples.awaiting.revision,
      decisions: pending.options.map((o, i) => ({
        disclosure_id: o.disclosure_id,
        decision: i === 0 ? "allow" : "deny",
      })),
    });
    await screen.findByRole("heading", { name: "Suspicious" }, { timeout: 3000 });
  });
});

describe("progress", () => {
  test("polling survives a dropped connection and stops at the report", async () => {
    const backend = fakeBackend({
      ...happy(),
      [STATUS]: [{ body: running }, "offline", { body: done }],
    });
    const user = await toPreview();
    await user.click(screen.getByRole("button", { name: /^Analyze/ }));
    expect(await screen.findByText(/connection dropped/)).toBeInTheDocument();
    await screen.findByRole("heading", { name: "Suspicious" }, { timeout: 4000 });
    const polls = backend.count(STATUS);
    await new Promise((resolve) => setTimeout(resolve, 900));
    expect(backend.count(STATUS)).toBe(polls);
  });

  test("a scan without a report is not presented as a result", async () => {
    fakeBackend({ ...happy(), [STATUS]: { body: { ...running, status: "failed" } } });
    const user = await toPreview();
    await user.click(screen.getByRole("button", { name: /^Analyze/ }));
    await screen.findByRole("heading", { name: "No report could be made" });
  });

  test("an ended session returns to the start and says why", async () => {
    fakeBackend({ ...happy(), [STATUS]: failure(401, "invalid_session") });
    const user = await toPreview();
    await user.click(screen.getByRole("button", { name: /^Analyze/ }));
    expect(await screen.findByText(/no longer available/)).toBeInTheDocument();
    expect(screen.getByLabelText("Or paste an address")).toHaveValue("");
  });
});

describe("cleanup", () => {
  test("a report disappears after 30 idle minutes, even if a click wakes the tab", async () => {
    const backend = fakeBackend(happy());
    const user = await toPreview();
    await user.click(screen.getByRole("button", { name: /^Analyze/ }));
    await screen.findByRole("heading", { name: "Suspicious" });
    const later = Date.now() + 30 * 60_000;
    vi.spyOn(Date, "now").mockReturnValue(later);
    fireEvent.pointerDown(document.body);
    expect(await screen.findByText(/Cleared after 30 minutes/)).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Suspicious" })).not.toBeInTheDocument();
    expect(backend.count("DELETE /sessions/current")).toBe(1);
  });

  test("clearing says so when the server could not confirm it", async () => {
    fakeBackend({ ...happy(), "DELETE /sessions/current": "offline" });
    const user = await toPreview();
    await user.click(screen.getByRole("button", { name: "Use another code or address" }));
    expect(await screen.findByText(/could not be reached, so its copy/)).toBeInTheDocument();
  });

  test("leaving the page ends the session", async () => {
    const backend = fakeBackend(happy());
    await toPreview();
    fireEvent(window, new Event("pagehide"));
    await waitFor(() => expect(backend.count("DELETE /sessions/current")).toBe(1));
    expect(backend.calls.at(-1)!.token).toBe("Bearer token-1");
  });
});

describe("health", () => {
  test.each([
    ["available", false],
    ["unknown", false],
    ["degraded", true],
  ] as const)("a live service that is %s warns of a fault: %s", async (status, warns) => {
    fakeBackend({
      "GET /health": { body: { ...examples.health, fixture_mode: false, status } },
    });
    render(<App />);
    if (warns) expect(await screen.findByText(/services are unavailable/)).toBeInTheDocument();
    else {
      if (status === "unknown")
        expect(await screen.findByText("Status unknown")).toBeInTheDocument();
      expect(screen.queryByText(/outside services/)).not.toBeInTheDocument();
    }
  });

  test("an unreachable service is announced and can be retried", async () => {
    fakeBackend({ "GET /health": ["offline", { body: examples.health }] });
    const user = userEvent.setup();
    render(<App />);
    expect(await screen.findByRole("alert")).toHaveTextContent("can't reach its server");
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText(/Demo mode/)).toBeInTheDocument();
  });
});
