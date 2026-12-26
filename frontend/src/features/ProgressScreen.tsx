import { useEffect, useState } from "react";
import { Steps } from "@/components/Steps";
import { ConsentDialog } from "./ConsentDialog";
import type { Problem } from "./useScan";
import type { InvestigationView } from "@/api/types";
import { Address } from "@/components/Address";
import { Message } from "@/components/Message";
import { ModuleMark } from "@/components/ModuleMark";
import { ScreenTitle } from "@/components/ScreenTitle";
import { Button } from "@/components/ui/button";
import { CHECK, checkStatus, sourceName } from "@/lib/labels";
import { plural } from "@/lib/utils";

type Props = {
  view: InvestigationView | null;
  providers: Record<string, string>;
  busy: boolean;
  problem: Problem | null;
  reconnecting: boolean;
  onAnswer: (allowed: ReadonlySet<string>) => void;
  onCancel: () => void;
  onRestart: () => void;
};

/** Counts from when this screen opened, so a wrong device clock does not matter. */
function useSecondsLeft(view: InvestigationView | null) {
  const [opened] = useState(() => performance.now());
  const [now, setNow] = useState(opened);
  useEffect(() => {
    const timer = setInterval(() => setNow(performance.now()), 1_000);
    return () => clearInterval(timer);
  }, []);
  if (!view) return null;
  const total = Date.parse(view.deadline_at) - Date.parse(view.started_at);
  return Math.max(0, Math.ceil((total - (now - opened)) / 1_000));
}

export function ProgressScreen(props: Props) {
  const { view, providers, busy, problem, reconnecting, onAnswer, onCancel, onRestart } = props;
  const secondsLeft = useSecondsLeft(view);
  const timeline = view?.timeline ?? [];
  const current = timeline.findLast((a) => a.status === "running") ?? timeline.at(-1);
  const pending = view?.pending_consent;

  return (
    <main className="flow shell">
      <Steps current={2} />
      <div className="panel review">
        <div className="flex items-center gap-5 sm:gap-8">
          <ModuleMark symbol="scanning" className="text-ink size-14 sm:size-20" />
          <div className="min-w-0">
            <ScreenTitle>
              {pending ? "Waiting for your answer" : "Checking the address"}
            </ScreenTitle>
            <p aria-live="polite" className="text-ink mt-2">
              {current ? current.purpose : "Starting the scan"}
            </p>
            {secondsLeft !== null && (
              <p className="text-quiet text-sm">
                Stops within {plural(secondsLeft, "second")}, with whatever has been found.
              </p>
            )}
          </div>
        </div>

        {reconnecting && (
          <Message tone="info" className="bg-mist mt-6">
            The connection dropped. Trying again. The scan keeps running on the server.
          </Message>
        )}
        {problem && !pending && (
          <Message tone="error" className="mt-6">
            {problem.message}
          </Message>
        )}

        <div className="mt-6 flex flex-wrap gap-x-6">
          <Button variant="outline" onClick={onCancel} disabled={busy || !view}>
            Stop and show findings
          </Button>
          <Button variant="text" onClick={onRestart}>
            Delete this scan
          </Button>
        </div>

        {timeline.length > 0 && (
          <section aria-labelledby="steps" className="mt-10">
            <h2 id="steps" className="text-2xl font-bold">
              Steps so far
            </h2>
            <ol className="border-line divide-line mt-3 divide-y border-y">
              {timeline.map((action) => {
                const target = view?.targets.find((t) => t.target_id === action.target_id);
                return (
                  <li key={action.action_id} className="grid gap-x-6 py-3 sm:grid-cols-[13rem_1fr]">
                    <div>
                      <p className="font-bold">{CHECK[action.check]}</p>
                      <p className="text-quiet">{sourceName(action.provider_id, providers)}</p>
                    </div>
                    <div className="min-w-0">
                      <p>{action.outcome ?? checkStatus(action.status)}</p>
                      {target && <Address className="text-quiet" address={target.masked} />}
                    </div>
                  </li>
                );
              })}
            </ol>
          </section>
        )}
      </div>
      {pending && (
        <ConsentDialog
          key={pending.request_id}
          pending={pending}
          busy={busy}
          problem={problem}
          secondsLeft={secondsLeft}
          onAnswer={onAnswer}
          onCancel={onCancel}
        />
      )}
    </main>
  );
}
