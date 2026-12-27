import { ArrowRight, EyeOff, Globe2, SlidersHorizontal } from "lucide-react";
import { Steps } from "@/components/Steps";
import { useState } from "react";
import { Permissions } from "./Permissions";
import type { Problem } from "./useScan";
import type { Candidate, DisclosureOption, Preview } from "@/api/types";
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

/** The recipients a complete result still needs. One allowed recipient per kind of check is enough. */
function neededButOff(options: DisclosureOption[], allowed: ReadonlySet<string>): string[] {
  const kinds = new Map<string, DisclosureOption[]>();
  for (const option of options)
    if (option.essential) kinds.set(option.check, [...(kinds.get(option.check) ?? []), option]);
  return [...kinds.values()]
    .filter((same) => !same.some((option) => allowed.has(option.disclosure_id)))
    .map((same) => same.map((option) => option.provider_name).join(" or "));
}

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
  const off = chosen ? neededButOff(chosen.disclosures, allowed) : [];

  return (
    <main className="flow shell">
      <Steps current={1} />
      <div className="panel review">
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
                    "border-line rounded-xl grid grid-cols-[auto_minmax(0,1fr)] items-start gap-x-4 border p-4",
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
            <div className="target">
              <Globe2 size={23} className="text-ink mt-1" aria-hidden />
              <div className="min-w-0">
                <Address
                  className="block text-xl leading-snug sm:text-2xl"
                  address={candidates[0].masked_label}
                  domain={candidates[0].registrable_domain}
                />
                <p className="text-quiet mt-2 text-sm flex gap-2 items-center">
                  <EyeOff size={15} aria-hidden />
                  {candidates[0].selectable
                    ? "Nothing has been contacted yet. Private-looking parts are shown as ***."
                    : candidates[0].reason}
                </p>
              </div>
            </div>
          )
        )}

        {chosen && (
          <section aria-labelledby="permissions" className="mt-7">
            <h2 id="permissions" className="flex items-center gap-2 text-xl">
              <SlidersHorizontal aria-hidden size={19} className="text-ink" />
              Choose who may be contacted
            </h2>
            {chosen.disclosures.length > 0 ? (
              <>
                <p className="text-quiet text-sm mt-2 mb-5">
                  Everything is off until you allow it. QRShield still inspects the address itself
                  if you allow nothing.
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
      </div>
      <div className="decision-bar">
        {off.length > 0 && (
          <Message tone="info">
            <p className="text-sm">
              <strong>Not allowed:</strong> {off.join(", ")}. Without{" "}
              {off.length > 1 ? "these checks" : "this check"}, the result will normally be
              Inconclusive.
            </p>
          </Message>
        )}
        {problem && (
          <Message tone="error" className="mt-6">
            {problem.message}
          </Message>
        )}
        <div className="flex flex-wrap gap-3 items-center sm:justify-between sm:flex-row-reverse">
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
                    : "Analyze without outside checks"}{" "}
              <ArrowRight size={17} aria-hidden />
            </Button>
          )}
          <Button variant={usable ? "text" : "primary"} disabled={busy} onClick={onRestart}>
            Use another code or address
          </Button>
        </div>
      </div>
    </main>
  );
}
