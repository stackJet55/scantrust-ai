import { cleanup, render, screen, within } from "@testing-library/react";
import { expect, test, vi } from "vitest";
import { examples } from "./backend";
import type { Report } from "@/api/types";
import { Address } from "@/components/Address";
import { ReportScreen } from "@/features/report/ReportScreen";

const show = (report: Report) =>
  render(<ReportScreen report={report} providers={{}} onRestart={vi.fn()} />).container;

test.each([
  ["highRisk", "High risk", "risk"],
  ["suspicious", "Suspicious", "warning"],
  ["allDeclined", "Inconclusive", "question"],
  ["noWarning", "No strong warning observed", "ring"],
] as const)("%s shows its words, its own symbol and guidance", (key, words, symbol) => {
  const report = examples[key];
  const container = show(report);
  expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(words);
  expect(container.querySelector("[data-symbol]")).toHaveAttribute("data-symbol", symbol);
  expect(screen.getByText(report.verdict.guidance)).toBeInTheDocument();
  expect(container.querySelector("a")).toBeNull();
});

test("next steps are told once, in the backend's order, and only when there are any", () => {
  show(examples.allDeclined);
  expect(screen.getByRole("heading", { name: "What to do next" })).toBeInTheDocument();
  const step = screen.getByText(/allow the declined checks/).closest("li")!;
  const declined = examples.allDeclined.guidance.filter((g) => g.code !== "verdict");
  const addresses = within(step).getAllByRole("listitem");
  expect(addresses.map((item) => item.textContent)).toEqual(declined.map((g) => g.masked_target));
  cleanup();
  show(examples.noWarning);
  expect(screen.queryByRole("heading", { name: "What to do next" })).not.toBeInTheDocument();
});

test("an inconclusive report says what the source answered about the final address", () => {
  const { final } = examples.noWarning;
  const reason = "The source has no report about this address. That is not a clean result.";
  show({
    ...examples.noWarning,
    verdict: { ...examples.noWarning.verdict, verdict: "Inconclusive" },
    missing_checks: [
      {
        check: "reputation",
        provider_id: "VirusTotal",
        masked_target: final!.masked,
        status: "unavailable",
        reason,
      },
    ],
  });
  expect(screen.getByText(`VirusTotal: ${reason}`)).toBeInTheDocument();
});

test("a missing score is not shown as zero", () => {
  show({ ...examples.allDeclined, score: null });
  expect(screen.getByText("Not assessed", { selector: "p" })).toBeInTheDocument();
  expect(screen.queryByText(/out of 100/)).not.toBeInTheDocument();
});

test("the listed points come from the backend and a capped total says so", () => {
  show({ ...examples.suspicious, score: { raw: 120, capped: 100 } });
  expect(screen.getByText("+25")).toBeInTheDocument();
  expect(screen.getByText("+10")).toBeInTheDocument();
  expect(screen.getByText("Total, limited from 120")).toBeInTheDocument();
});

test("an unconfirmed ending is never called final", () => {
  show({ ...examples.suspicious, final: null });
  expect(screen.getByText("bit.ly leads to an end we could not confirm")).toBeInTheDocument();
  expect(screen.getByText(/Not confirmed as the final address/)).toBeInTheDocument();
  expect(screen.queryByText(/Final address:/)).not.toBeInTheDocument();
});

test("failed checks stay visible when coverage is complete", () => {
  show(examples.suspicious);
  expect(screen.getByText("Complete")).toBeInTheDocument();
  expect(screen.getByText("Checks that did not finish")).toBeInTheDocument();
});

test.each([
  ["https://paypal.com.example.net/login", "example.net", "example.net"],
  ["https://example.net/example.net", "example.net", "example.net"],
  ["https://evil.test/?u=example.net", "example.net", null],
])("%s highlights only the controlling domain in the host", (address, domain, strong) => {
  const { container } = render(<Address address={address} domain={domain} />);
  expect(container.textContent).toBe(address);
  expect(container.querySelector("strong")?.textContent ?? null).toBe(strong);
  expect(container.querySelectorAll("strong").length).toBeLessThanOrEqual(1);
});
