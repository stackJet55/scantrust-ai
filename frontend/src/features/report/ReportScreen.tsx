import {
  ChartNoAxesColumn,
  ClipboardList,
  FileSearch,
  Info,
  ListChecks,
  RotateCcw,
  Route as RouteIcon,
  ScanSearch,
  Signpost,
  type LucideIcon,
} from "lucide-react";
import type { ReactNode } from "react";
import { CoverageList, ScoreTally } from "./Assessment";
import { Details } from "./Details";
import { Findings, NotChecked } from "./Findings";
import { Route } from "./Route";
import type { Report } from "@/api/types";
import { Address } from "@/components/Address";
import { ModuleMark } from "@/components/ModuleMark";
import { ScreenTitle } from "@/components/ScreenTitle";
import { Steps } from "@/components/Steps";
import { Button } from "@/components/ui/button";
import { STOP_REASON, VERDICT, formatTime, sourceName } from "@/lib/labels";
import { cn } from "@/lib/utils";
import "@/styles/report.css";

function Section({
  title,
  icon: Icon,
  children,
}: {
  title: string;
  icon: LucideIcon;
  children: ReactNode;
}) {
  return (
    <section className="panel report-section">
      <h2>
        <Icon aria-hidden size={20} />
        {title}
      </h2>
      {children}
    </section>
  );
}

/** The backend's advice beyond the verdict's own, told once with every address it concerns. */
function NextSteps({ report }: { report: Report }) {
  const steps = new Map<string, string[]>();
  for (const { code, text, masked_target } of report.guidance) {
    if (code !== "verdict") steps.set(text, [...(steps.get(text) ?? []), masked_target]);
  }
  if (steps.size === 0) return null;
  return (
    <Section title="What to do next" icon={Signpost}>
      <ul className="space-y-4">
        {[...steps].map(([text, addresses]) => (
          <li key={text}>
            <p className="font-semibold">{text}</p>
            <ul className="mt-1 space-y-1">
              {addresses.map((address) => (
                <li key={address}>
                  <Address className="text-quiet" address={address} />
                </li>
              ))}
            </ul>
          </li>
        ))}
      </ul>
    </Section>
  );
}

type Props = { report: Report; providers: Record<string, string>; onRestart: () => void };

/** All verdicts, scores and coverage come directly from the policy engine. */
export function ReportScreen({ report, providers, onRestart }: Props) {
  const { verdict } = report;
  const look = VERDICT[verdict.verdict];
  const destination = report.final ?? report.last_confirmed;
  const stoppedEarly = !["all_questions_resolved", "no_permitted_action"].includes(
    report.stop_reason,
  );
  // The engine's reason says that a lookup is missing. This adds what each source said about it.
  const lookups =
    verdict.verdict === "Inconclusive"
      ? report.missing_checks.filter(
          (missing) =>
            missing.check === "reputation" &&
            missing.provider_id &&
            missing.masked_target === report.final?.masked,
        )
      : [];
  return (
    <main className={cn("shell report flow", look.band)}>
      <Steps current={3} />
      <div className="report-toolbar">
        <p>
          <strong>Scan report</strong>{" "}
          <span>
            Policy {report.policy_version} · {formatTime(report.analysis_time)}
          </span>
        </p>
        <Button variant="outline" onClick={onRestart}>
          <RotateCcw size={16} aria-hidden />
          Clear and start a new scan
        </Button>
      </div>
      {report.contains_simulated_evidence && (
        <p className="report-note">
          <Info aria-hidden size={17} />
          <span>
            <strong>Demo result.</strong> Some checks used simulated data. This report cannot
            establish the risk of a real site.
          </span>
        </p>
      )}
      {stoppedEarly && (
        <p className="report-note">
          <Info aria-hidden size={17} />
          <span>
            <strong>Stopped early.</strong> {STOP_REASON[report.stop_reason]}
          </span>
        </p>
      )}
      <div className="verdict panel">
        <ModuleMark symbol={look.symbol} className="verdict-icon" />
        <div>
          <ScreenTitle>{verdict.verdict}</ScreenTitle>
          <p className="guidance">{verdict.guidance}</p>
          <p className="verdict-reason">{verdict.reason}</p>
          {lookups.map((lookup) => (
            <p key={lookup.provider_id} className="verdict-reason">
              {sourceName(lookup.provider_id, providers)}: {lookup.reason}
            </p>
          ))}
          <p className="destination-summary">
            {report.final
              ? "Final domain"
              : destination
                ? "Last confirmed host"
                : "Destination unconfirmed"}{" "}
            {destination && <bdi>{report.final?.registrable_domain ?? destination.host}</bdi>}
          </p>
        </div>
      </div>
      <NextSteps report={report} />
      <div className="report-grid">
        <Section title="Score" icon={ChartNoAxesColumn}>
          <ScoreTally report={report} />
        </Section>
        <Section title="How much was checked" icon={ListChecks}>
          <CoverageList report={report} />
        </Section>
      </div>
      <Section title="Where it goes" icon={RouteIcon}>
        <Route report={report} />
      </Section>
      <Section title="Why this result" icon={ScanSearch}>
        <Findings report={report} providers={providers} />
      </Section>
      {report.missing_checks.length > 0 && (
        <Section title="Checks that did not finish" icon={FileSearch}>
          <NotChecked report={report} providers={providers} />
        </Section>
      )}
      <Section title="Full record" icon={ClipboardList}>
        <Details report={report} providers={providers} />
      </Section>
      <Section title="Limits of this report" icon={Info}>
        <ul className="list-disc pl-5 space-y-2 text-quiet">
          {report.limitations.map((text) => (
            <li key={text}>{text}</li>
          ))}
        </ul>
      </Section>
      <div className="flex justify-center mt-8">
        <Button onClick={onRestart}>
          <RotateCcw size={16} aria-hidden />
          Clear and start a new scan
        </Button>
      </div>
    </main>
  );
}
