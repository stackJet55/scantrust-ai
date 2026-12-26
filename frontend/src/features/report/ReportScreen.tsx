import type { ReactNode } from "react";
import { CoverageList, ScoreTally } from "./Assessment";
import { Details } from "./Details";
import { Findings, NotChecked } from "./Findings";
import { Route } from "./Route";
import type { Report } from "@/api/types";
import { Address } from "@/components/Address";
import { ModuleMark } from "@/components/ModuleMark";
import { ScreenTitle } from "@/components/ScreenTitle";
import { Button } from "@/components/ui/button";
import { STOP_REASON, VERDICT, formatTime } from "@/lib/labels";
import { cn } from "@/lib/utils";

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="border-line grid gap-x-10 gap-y-3 border-t-2 py-9 lg:grid-cols-[13rem_1fr]">
      <h2 className="text-2xl leading-tight font-bold">{title}</h2>
      <div className="min-w-0">{children}</div>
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
    <Section title="What to do next">
      <ul className="max-w-[70ch] space-y-4">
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

/** Shows the backend's report as it is. Nothing here scores or judges an address. */
export function ReportScreen({ report, providers, onRestart }: Props) {
  const { verdict } = report;
  const look = VERDICT[verdict.verdict];
  const stoppedEarly = !["all_questions_resolved", "no_permitted_action"].includes(
    report.stop_reason,
  );
  return (
    <main className="flex-1">
      <div className={cn("px-5 py-9 sm:px-8 sm:py-14", look.band)}>
        <div className="mx-auto flex max-w-6xl flex-col gap-6 sm:flex-row sm:items-center sm:gap-12">
          <ModuleMark symbol={look.symbol} className="size-24 sm:size-44" />
          <div className="min-w-0">
            <ScreenTitle className="text-[clamp(2.3rem,6vw,4.5rem)] leading-[1.02] tracking-tight">
              {verdict.verdict}
            </ScreenTitle>
            <p className="mt-3 max-w-[50ch] text-xl leading-snug font-bold sm:text-2xl">
              {verdict.guidance}
            </p>
            <p className="mt-3 max-w-[65ch]">{verdict.reason}</p>
          </div>
        </div>
      </div>

      <div className="mx-auto max-w-6xl px-5 sm:px-8">
        <div className="py-6">
          {report.contains_simulated_evidence && (
            <p>
              <strong>Demo result.</strong> Some evidence is made-up test data. Don't use this
              report to judge a real address.
            </p>
          )}
          {stoppedEarly && (
            <p>
              <strong>Stopped early.</strong> {STOP_REASON[report.stop_reason]}
            </p>
          )}
          <p className="text-quiet">Checked {formatTime(report.analysis_time)}</p>
        </div>
        <NextSteps report={report} />
        <Section title="Where it goes">
          <Route report={report} />
        </Section>
        <Section title="Why this result">
          <Findings report={report} providers={providers} />
        </Section>
        <Section title="Score">
          <ScoreTally report={report} />
        </Section>
        <Section title="How much was checked">
          <CoverageList report={report} />
          <NotChecked report={report} providers={providers} />
        </Section>
        <Section title="Limits of this report">
          <ul className="max-w-[70ch] list-disc space-y-1 pl-5">
            {report.limitations.map((text) => (
              <li key={text}>{text}</li>
            ))}
          </ul>
        </Section>
        <Section title="Full record">
          <Details report={report} providers={providers} />
        </Section>
        <div className="pb-14">
          <Button onClick={onRestart}>Clear and start a new scan</Button>
        </div>
      </div>
    </main>
  );
}
