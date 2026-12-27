import { Activity, ChevronDown, Moon, Sun, X } from "lucide-react";
import { Popover } from "radix-ui";
import { useEffect, useState } from "react";
import type { HealthState } from "./useHealth";
import { Button } from "@/components/ui/button";
import { capability } from "@/lib/labels";

const STATE = {
  available: "Available",
  degraded: "Limited",
  unavailable: "Unavailable",
  unknown: "Unknown",
};

function HealthStatus({ health }: { health: HealthState }) {
  if (
    typeof health === "string" ||
    (health.investigation_ready && !health.fixture_mode && health.status === "available")
  )
    return null;
  const status =
    !health.investigation_ready || health.status === "unavailable"
      ? "Unavailable"
      : health.fixture_mode
        ? "Demo mode"
        : STATE[health.status];
  return (
    <Popover.Root>
      <Popover.Trigger className="health">
        <span>{status}</span> <ChevronDown aria-hidden size={14} />
        <span className="sr-only">See what works</span>
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Content
          sideOffset={12}
          collisionPadding={12}
          align="end"
          className="panel capabilities"
          aria-label="Service status"
        >
          <h2 className="flex items-center gap-2">
            <Activity size={19} aria-hidden /> Service status
          </h2>
          <p className="text-quiet text-sm my-2">
            {health.fixture_mode
              ? "Outside checks use simulated data. Nothing leaves this system."
              : "Current availability of each check."}
          </p>
          <ul>
            {health.capabilities.map((item) => (
              <li key={item.name}>
                <div>
                  <strong>{capability(item.name)}</strong>
                  <p className="text-quiet text-xs">{item.detail}</p>
                </div>
                <span className="text-sm">{STATE[item.state]}</span>
              </li>
            ))}
          </ul>
          <Popover.Close className="close" aria-label="Close status">
            <X size={18} />
          </Popover.Close>
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  );
}

export function Header({ health, onRetry }: { health: HealthState; onRetry: () => void }) {
  const [light, setLight] = useState(false);
  useEffect(() => {
    document.documentElement.classList.toggle("light", light);
    return () => document.documentElement.classList.remove("light");
  }, [light]);
  const Theme = light ? Moon : Sun;
  const limited =
    typeof health !== "string" && (!health.investigation_ready || health.status === "unavailable");
  return (
    <>
      <header className="topbar">
        <div className="shell flex items-center justify-between">
          <div className="brand">
            <img src="/icon.svg" alt="" />
            QRShield
          </div>
          <div className="tools flex items-center">
            <HealthStatus health={health} />
            <button
              className="nav-control theme"
              onClick={() => setLight(!light)}
              aria-label={light ? "Switch to dark mode" : "Switch to light mode"}
            >
              <Theme size={19} aria-hidden />
            </button>
          </div>
        </div>
      </header>
      {health === "unreachable" ? (
        <div className="service-notice" role="alert">
          QRShield can't reach its server, so scans won't work yet.{" "}
          <Button variant="text" onClick={onRetry}>
            Try again
          </Button>
        </div>
      ) : limited ? (
        <div className="service-notice" role="status">
          Scanning is limited right now.
        </div>
      ) : (
        typeof health !== "string" &&
        !health.fixture_mode &&
        health.status !== "available" && (
          <div className="service-notice" role="status">
            {health.status === "degraded"
              ? "Some outside services are unavailable."
              : "The status of outside services is unknown."}
          </div>
        )
      )}
    </>
  );
}
