import { EvidenceList } from "./EvidenceList";
import type { Report } from "@/api/types";
import { Address } from "@/components/Address";
import { CHECK, FINDING, checkStatus, sourceName } from "@/lib/labels";
import { cn } from "@/lib/utils";

type Props = { report: Report; providers: Record<string, string> };

/** The backend already sorted these (FRD RP-01). Keep its order. */
export function Findings({ report, providers }: Props) {
  // Checks that did not finish are listed once, under "How much was checked".
  const findings = report.findings.filter((finding) => finding.kind !== "source_unavailable");
  if (findings.length === 0) {
    return (
      <p className="max-w-[65ch]">
        No warning signs were found in the checks that finished. That does not prove the address is
        safe.
      </p>
    );
  }
  return (
    <ol className="findings grid gap-6">
      {findings.map((finding, index) => (
        <li key={index}>
          <h3 className="text-xl leading-snug font-bold">{finding.title}</h3>
          <p
            className={cn(
              "text-quiet",
              finding.kind === "corroborated_detection" && "text-risk font-bold",
            )}
          >
            {FINDING[finding.kind]}
            {finding.contribution > 0 && `, ${finding.contribution} points`}
          </p>
          <p className="mt-1 max-w-[70ch]">{finding.explanation}</p>
          {finding.masked_targets.map((target) => (
            <Address key={target} className="block font-semibold" address={target} />
          ))}
          {finding.evidence_ids.length > 0 && (
            <details className="group mt-1">
              <summary className="text-ink w-fit py-2 font-semibold">
                <span className="group-open:hidden">Show evidence</span>
                <span className="hidden group-open:inline">Hide evidence</span>
                <span className="sr-only"> for {finding.title}</span>
              </summary>
              <div className="pt-2">
                <EvidenceList ids={finding.evidence_ids} report={report} providers={providers} />
              </div>
            </details>
          )}
        </li>
      ))}
    </ol>
  );
}

export function NotChecked({ report, providers }: Props) {
  if (report.missing_checks.length === 0) return null;
  return (
    <>
      <p className="text-quiet max-w-[65ch]">
        These gaps can include optional checks, even when essential coverage is complete.
      </p>
      <ul className="border-line divide-line mt-3 divide-y border-y">
        {report.missing_checks.map((missing, index) => (
          <li key={index} className="grid gap-x-6 py-3 sm:grid-cols-[15rem_1fr]">
            <div>
              <p className="font-bold">{CHECK[missing.check]}</p>
              {missing.provider_id && (
                <p className="text-quiet">{sourceName(missing.provider_id, providers)}</p>
              )}
            </div>
            <div className="min-w-0">
              <p className="font-semibold">{checkStatus(missing.status)}</p>
              <p>{missing.reason}</p>
              <Address className="text-quiet" address={missing.masked_target} />
            </div>
          </li>
        ))}
      </ul>
    </>
  );
}
