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
      <div className="score">
        <div className="gauge">
          <svg aria-hidden viewBox="0 0 110 110" fill="none" strokeWidth="8">
            <circle cx="55" cy="55" r="49" stroke="var(--color-line)" />
            <circle
              cx="55"
              cy="55"
              r="49"
              stroke="currentColor"
              pathLength="100"
              strokeDasharray="100"
              strokeDashoffset={100 - score.capped}
              transform="rotate(-90 55 55)"
            />
          </svg>
          <span>
            {score.capped}
            <span className="sr-only"> out of 100</span>
          </span>
        </div>
        <div>
          <strong>Warning points</strong>
          <p className="text-quiet text-sm">Maximum 100</p>
        </div>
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
      <div className="coverage">
        <strong>{status}</strong>
        <span>
          {done} of {checks.length} essential checks
        </span>
      </div>
      <div aria-hidden className="coverage-bar">
        {checks.map((c) => (
          <span key={c.check} className={c.satisfied ? "filled" : ""} />
        ))}
      </div>
      <ul className="border-line divide-line mt-4 divide-y border-y">
        {checks.map((check) => {
          const Icon = check.satisfied ? Check : Minus;
          return (
            <li key={check.check} className="grid grid-cols-[auto_1fr] gap-x-3 py-3">
              <Icon aria-hidden className="mt-0.5 size-5 text-ink" strokeWidth={3} />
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
