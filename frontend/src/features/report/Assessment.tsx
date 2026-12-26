import { Check, Minus } from "lucide-react";
import type { Report } from "@/api/types";
import { ESSENTIAL } from "@/lib/labels";

export function ScoreTally({ report }: { report: Report }) {
  const { score, rules } = report;
  if (!score) {
    return (
      <>
        <p className="text-4xl font-extrabold">Not assessed</p>
        <p className="mt-2 max-w-[65ch]">
          No warning sign could be evaluated, so there is no score. This is not the same as zero.
        </p>
      </>
    );
  }
  const counted = rules.filter((rule) => rule.contribution > 0);
  return (
    <>
      <p className="text-4xl font-extrabold">
        {score.capped} <span className="text-2xl font-bold">out of 100 warning points</span>
      </p>
      <div aria-hidden className="bg-mist border-ink mt-3 h-5 border-2">
        <div className="bg-ink h-full" style={{ width: `${score.capped}%` }} />
      </div>
      {counted.length > 0 ? (
        <table className="mt-5 w-full max-w-[40rem]">
          <caption className="sr-only">Points added by each warning sign</caption>
          <tbody>
            {counted.map((rule) => (
              <tr key={rule.rule_id} className="border-line border-b">
                <th scope="row" className="py-2 pr-4 text-left font-normal">
                  {rule.title}
                </th>
                <td className="py-2 text-right font-bold tabular-nums">+{rule.contribution}</td>
              </tr>
            ))}
            <tr>
              <th scope="row" className="py-2 pr-4 text-left font-bold">
                Total{score.raw !== score.capped && `, limited from ${score.raw}`}
              </th>
              <td className="py-2 text-right font-bold tabular-nums">{score.capped}</td>
            </tr>
          </tbody>
        </table>
      ) : (
        <p className="mt-4">None of the warning signs that could be checked matched.</p>
      )}
      <p className="text-quiet mt-3 max-w-[65ch]">
        Points add up warning signs. They are not a probability, and a low score does not mean the
        address is safe.
      </p>
    </>
  );
}

export function CoverageList({ report }: { report: Report }) {
  const { status, checks } = report.coverage;
  const done = checks.filter((check) => check.satisfied).length;
  return (
    <>
      <p className="text-4xl font-extrabold">
        {status}{" "}
        <span className="text-2xl font-bold">
          {done} of {checks.length} essential checks
        </span>
      </p>
      <ul className="border-line divide-line mt-4 divide-y border-y">
        {checks.map((check) => {
          const Icon = check.satisfied ? Check : Minus;
          return (
            <li key={check.check} className="grid grid-cols-[auto_1fr] gap-x-3 py-3">
              <Icon aria-hidden className="mt-0.5 size-6" strokeWidth={3} />
              <div>
                <p className="font-bold">
                  {ESSENTIAL[check.check]}: {check.satisfied ? "done" : "not done"}
                </p>
                <p className="text-quiet">{check.reason}</p>
              </div>
            </li>
          );
        })}
      </ul>
    </>
  );
}
