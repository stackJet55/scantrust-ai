import { useState } from "react";
import { Permissions } from "./Permissions";
import type { Problem } from "./useScan";
import type { Candidate, Preview } from "@/api/types";
import { Address } from "@/components/Address";
import { Message } from "@/components/Message";
import { ScreenTitle } from "@/components/ScreenTitle";
import { Button } from "@/components/ui/button";
import { CANDIDATE } from "@/lib/labels";
import { cn, plural } from "@/lib/utils";

type Props = {
  preview: Preview;
  busy: boolean;
  problem: Problem | null;
  onAnalyze: (candidate: Candidate, allowed: ReadonlySet<string>) => void;
  onRestart: () => void;
};

const NOTHING: ReadonlySet<string> = new Set();

function title(preview: Preview, usable: number) {
  if (preview.candidates.length > 1)
    return usable ? "Choose the code to check" : "None of these codes can be checked";
  if (!usable) return "This code can't be checked";
  return preview.input_type === "image" ? "This code points to" : "The address you entered";
}

export function PreviewScreen({ preview, busy, problem, onAnalyze, onRestart }: Props) {
  const { candidates } = preview;
  const usable = candidates.filter((candidate) => candidate.selectable).length;
  const several = candidates.length > 1;
  const [chosenId, setChosenId] = useState(several ? null : candidates[0]?.candidate_id);
  const [allowed, setAllowed] = useState(NOTHING);
  const chosen = candidates.find((c) => c.candidate_id === chosenId && c.selectable);

  return (
    <main className="mx-auto w-full max-w-4xl flex-1 px-5 py-8 sm:px-8 sm:py-12">
      <ScreenTitle>{title(preview, usable)}</ScreenTitle>

      {several ? (
        <fieldset className="mt-6">
          <legend className="text-quiet mb-3">
            The image holds {candidates.length} codes. Only web addresses can be checked.
          </legend>
          <div className="grid gap-3">
            {candidates.map((candidate, index) => (
              <label
                key={candidate.candidate_id}
                className={cn(
                  "border-line grid grid-cols-[auto_1fr] items-start gap-x-4 border-2 p-4",
                  candidate.selectable ? "cursor-pointer" : "bg-mist",
                  chosenId === candidate.candidate_id && "border-ink bg-mist",
                )}
              >
                <input
                  type="radio"
                  name="candidate"
                  className="accent-ink mt-1 size-5"
                  disabled={!candidate.selectable || busy}
                  checked={chosenId === candidate.candidate_id}
                  onChange={() => {
                    setChosenId(candidate.candidate_id);
                    setAllowed(NOTHING);
                  }}
                />
                <span className="min-w-0">
                  <span className="block font-bold">
                    Code {index + 1}: {CANDIDATE[candidate.type]}
                    {!candidate.selectable && ", not analyzable"}
                  </span>
                  <Address
                    className="block text-lg"
                    address={candidate.masked_label}
                    domain={candidate.registrable_domain}
                  />
                  {!candidate.selectable && (
                    <span className="text-quiet block">{candidate.reason}</span>
                  )}
                </span>
              </label>
            ))}
          </div>
        </fieldset>
      ) : (
        candidates[0] && (
          <div className="bg-mist mt-5 p-5 sm:p-7">
            <Address
              className="block text-2xl leading-snug sm:text-3xl"
              address={candidates[0].masked_label}
              domain={candidates[0].registrable_domain}
            />
            <p className="text-quiet mt-3">
              {candidates[0].selectable
                ? "Nothing has been contacted yet. Private-looking parts are shown as ***."
                : candidates[0].reason}
            </p>
          </div>
        )
      )}

      {chosen && (
        <section aria-labelledby="permissions" className="mt-10">
          <h2 id="permissions" className="text-2xl font-bold">
            Choose who may be contacted
          </h2>
          {chosen.disclosures.length > 0 ? (
            <>
              <p className="mt-1 mb-4 max-w-[65ch]">
                Everything is off until you allow it. QRShield still inspects the address itself if
                you allow nothing.
              </p>
              <Permissions
                options={chosen.disclosures}
                allowed={allowed}
                onChange={setAllowed}
                disabled={busy}
              />
            </>
          ) : (
            <p className="mt-1 max-w-[65ch]">
              No outside checks are set up. QRShield will only inspect the address itself, so the
              result will be partial.
            </p>
          )}
        </section>
      )}

      {problem && (
        <Message tone="error" className="mt-6">
          {problem.message}
        </Message>
      )}
      <div className="mt-8 flex flex-wrap items-center gap-x-6 gap-y-3">
        {usable > 0 && (
          <Button
            disabled={!chosen || busy}
            onClick={() => chosen && onAnalyze(chosen, allowed)}
            className="text-lg"
          >
            {busy
              ? "Starting…"
              : !chosen
                ? "Analyze"
                : allowed.size
                  ? `Analyze with ${plural(allowed.size, "recipient")} allowed`
                  : "Analyze without outside checks"}
          </Button>
        )}
        <Button variant={usable ? "text" : "primary"} disabled={busy} onClick={onRestart}>
          Use another code or address
        </Button>
      </div>
    </main>
  );
}
