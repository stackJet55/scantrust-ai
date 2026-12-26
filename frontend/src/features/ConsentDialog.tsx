import { useState } from "react";
import { Permissions } from "./Permissions";
import type { Problem } from "./useScan";
import type { PendingConsent } from "@/api/types";
import { Message } from "@/components/Message";
import { Button } from "@/components/ui/button";
import { QuestionDialog } from "@/components/ui/dialog";
import { plural } from "@/lib/utils";

type Props = {
  pending: PendingConsent;
  busy: boolean;
  problem: Problem | null;
  secondsLeft: number | null;
  onAnswer: (allowed: ReadonlySet<string>) => void;
  onCancel: () => void;
};

export function ConsentDialog({ pending, busy, problem, secondsLeft, onAnswer, onCancel }: Props) {
  const [allowed, setAllowed] = useState<ReadonlySet<string>>(new Set());
  return (
    <QuestionDialog
      title="Allow checks on a new site?"
      description={
        <>
          <p className="wrap-anywhere">
            <bdi>{pending.reason}</bdi>.
          </p>
          {secondsLeft !== null && (
            <p>
              The scan is paused, but its time limit is not: {plural(secondsLeft, "second")} left.
            </p>
          )}
        </>
      }
    >
      <div className="mt-5">
        <Permissions
          options={pending.options}
          allowed={allowed}
          onChange={setAllowed}
          disabled={busy}
        />
      </div>
      {problem && (
        <Message tone="error" className="mt-4">
          {problem.message}
        </Message>
      )}
      <div className="border-line sticky bottom-0 -mx-5 mt-6 flex flex-wrap items-center gap-x-6 gap-y-1 border-t-2 bg-white shadow-[0_1rem_0_white] px-5 py-4 sm:-mx-8 sm:px-8">
        <Button disabled={busy} onClick={() => onAnswer(allowed)}>
          {allowed.size
            ? `Continue with ${plural(allowed.size, "recipient")} allowed`
            : "Continue without these checks"}
        </Button>
        <Button variant="text" disabled={busy} onClick={onCancel}>
          Stop and show findings
        </Button>
      </div>
    </QuestionDialog>
  );
}
