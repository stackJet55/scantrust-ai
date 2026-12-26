import type { HealthState } from "./useHealth";
import { Button } from "@/components/ui/button";
import { capability } from "@/lib/labels";

const STATE = {
  available: "Working",
  degraded: "Limited",
  unavailable: "Unavailable",
  unknown: "Not confirmed",
};

function summary(health: Exclude<HealthState, "loading" | "unreachable">) {
  if (!health.investigation_ready || health.status === "unavailable")
    return "Scanning is limited right now.";
  if (health.fixture_mode)
    return "Demo mode: outside checks use made-up test data, and nothing leaves this system.";
  if (health.status === "degraded") return "Some outside checks are unavailable.";
  if (health.status === "unknown") return "The status of outside checks is not known.";
  return null;
}

/** Shown before a scan starts, so nobody relies on a check that cannot run (NFR-03). */
export function HealthStatus({ health, onRetry }: { health: HealthState; onRetry: () => void }) {
  if (health === "loading") return null;
  if (health === "unreachable") {
    return (
      <div
        role="alert"
        className="bg-tape text-ink-deep flex flex-wrap items-center gap-x-4 px-5 py-1 sm:px-8"
      >
        <span>QRShield can't reach its server, so scans won't work yet.</span>
        <Button variant="text" onClick={onRetry}>
          Try again
        </Button>
      </div>
    );
  }
  const text = summary(health);
  if (!text) return null;
  return (
    <details className="bg-mist text-ink-deep px-5 sm:px-8">
      <summary className="py-2.5">
        {text} <span className="underline underline-offset-4">See what works</span>
      </summary>
      <ul className="grid gap-x-10 gap-y-1 pb-4 sm:grid-cols-2 lg:grid-cols-3">
        {health.capabilities.map((item) => (
          <li key={item.name}>
            <strong>{capability(item.name)}:</strong> {STATE[item.state]}. {item.detail}.
          </li>
        ))}
      </ul>
    </details>
  );
}
