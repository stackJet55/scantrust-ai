import type { Report } from "@/api/types";
import { Address } from "@/components/Address";
import { CHECK, checkStatus, formatTime, observed, sourceName } from "@/lib/labels";

type Props = { ids: string[]; report: Report; providers: Record<string, string> };

/** Reads records already in the report. Opening it never starts a lookup (FRD UI-04). */
export function EvidenceList({ ids, report, providers }: Props) {
  const wanted = new Set(ids);
  return (
    <ul className="grid gap-4">
      {report.evidence
        .filter((item) => wanted.has(item.evidence_id))
        .map((item) => {
          const target = report.targets.find((t) => t.target_id === item.target_id);
          const points = Object.entries(item.rule_contributions);
          return (
            <li key={item.evidence_id} className="border-line border-l-4 pl-4">
              <p className="font-bold">
                {CHECK[item.check]} by {sourceName(item.source, providers)}
                {item.simulated && " (test data)"}
              </p>
              {target && <Address className="block" address={target.masked} />}
              {item.status !== "completed" && <p>{checkStatus(item.status)}</p>}
              <p>{item.reason}</p>
              {observed(item.value).map((fact) => (
                <p key={fact} className="wrap-anywhere">
                  <bdi>{fact}</bdi>
                </p>
              ))}
              <p className="text-quiet">
                Record {item.evidence_id}, observed {formatTime(item.observed_at)}
                {points.length > 0 &&
                  `, supports ${points.map(([rule, n]) => `${rule} (${n} points)`).join(", ")}`}
              </p>
            </li>
          );
        })}
    </ul>
  );
}
