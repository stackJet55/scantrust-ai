import type { ReactNode } from "react";
import { EvidenceList } from "./EvidenceList";
import type { Report, RuleStatus } from "@/api/types";
import { Address } from "@/components/Address";
import { CHECK, RULE_STATUS, STOP_REASON, checkStatus, formatTime, sourceName } from "@/lib/labels";

function Panel({ title, children }: { title: string; children: ReactNode }) {
  return (
    <details className="border-line border-b">
      <summary className="py-3.5 text-lg font-bold">{title}</summary>
      <div className="pt-1 pb-6">{children}</div>
    </details>
  );
}

const ORDER: RuleStatus[] = ["matched", "not_matched", "not_assessed", "not_applicable"];

type Props = { report: Report; providers: Record<string, string> };

export function Details({ report, providers }: Props) {
  const versions = report.reference_versions;
  const targetOf = (id: string) => report.targets.find((target) => target.target_id === id);
  const reasonOf = (id: string) => report.evidence.find((item) => item.evidence_id === id)?.reason;

  return (
    <div className="border-line border-t">
      <Panel title={`All ${report.rules.length} warning signs`}>
        {ORDER.map((status) => {
          const rules = report.rules.filter((rule) => rule.status === status);
          if (rules.length === 0) return null;
          return (
            <div key={status} className="mb-6 last:mb-0">
              <h3 className="text-lg font-bold">{RULE_STATUS[status]}</h3>
              <ul className="mt-1 grid gap-3">
                {rules.map((rule) => (
                  <li key={rule.rule_id}>
                    <p className="font-semibold">
                      {rule.rule_id}: {rule.title}
                      {rule.contribution > 0
                        ? ` (+${rule.contribution})`
                        : ` (worth ${rule.points})`}
                    </p>
                    <p className="text-quiet">Matches when: {rule.criterion}</p>
                    <p>{rule.reason}</p>
                    {status === "matched" &&
                      rule.targets
                        .filter((target) => target.status === "matched")
                        .map((target) => (
                          <p key={target.target_id}>
                            <Address address={target.masked_target} />
                            {target.observed && (
                              <>
                                : <bdi className="wrap-anywhere">{target.observed}</bdi>
                              </>
                            )}
                          </p>
                        ))}
                  </li>
                ))}
              </ul>
            </div>
          );
        })}
      </Panel>

      <Panel title="Questions the scan tried to answer">
        <ul className="grid gap-3">
          {report.questions.map((question) => (
            <li key={question.question_id}>
              <p className="font-semibold">{question.text}</p>
              <p>
                {question.status === "answered" ? "Answered" : "Could not be answered"}.{" "}
                {question.reason}
              </p>
            </li>
          ))}
        </ul>
      </Panel>

      <Panel title={`Every step taken (${report.actions.length})`}>
        <ol className="grid list-decimal gap-4 pl-6">
          {report.actions.map((action) => {
            const target = targetOf(action.target_id);
            const triggers = action.trigger_evidence_ids.map(reasonOf).filter(Boolean);
            return (
              <li key={action.action_id} className="pl-1">
                <p className="font-semibold">
                  {CHECK[action.check]} by {sourceName(action.provider_id, providers)}:{" "}
                  {checkStatus(action.status)}
                  {/* Asking the model again is a new question, not a retry. */}
                  {action.attempt > 1 &&
                    `, ${action.check === "ai_planning" ? "question" : "attempt"} ${action.attempt}`}
                </p>
                {target && <Address className="block" address={target.masked} />}
                <p>Why: {action.purpose}</p>
                {triggers.length > 0 && <p>Prompted by: {triggers.join(" ")}</p>}
                {action.outcome && <p>Outcome: {action.outcome}</p>}
              </li>
            );
          })}
        </ol>
        <p className="mt-4 font-semibold">{STOP_REASON[report.stop_reason]}</p>
      </Panel>

      <Panel title={`All evidence (${report.evidence.length})`}>
        <EvidenceList
          ids={report.evidence.map((item) => item.evidence_id)}
          report={report}
          providers={providers}
        />
      </Panel>

      <Panel title="Your permissions">
        {report.consents.length === 0 ? (
          <p>No outside recipients were offered.</p>
        ) : (
          <ul className="grid gap-3">
            {report.consents.map((consent) => (
              <li key={consent.disclosure_id}>
                <p className="font-semibold">
                  {consent.decision === "allow" ? "Allowed" : "Declined"}:{" "}
                  {sourceName(consent.provider_id, providers)}
                </p>
                <p className="text-quiet">
                  {consent.fields.join(", ")} for{" "}
                  <bdi className="wrap-anywhere">{consent.target_scope}</bdi>,{" "}
                  {formatTime(consent.decided_at)}
                </p>
              </li>
            ))}
          </ul>
        )}
      </Panel>

      <Panel title="Policy and versions">
        <dl className="grid gap-x-6 sm:grid-cols-[16rem_1fr] [&_dd]:mb-2 [&_dd]:wrap-anywhere [&_dt]:font-semibold">
          <dt>Policy version</dt>
          <dd>{report.policy_version}</dd>
          <dt>Verdict rule used</dt>
          <dd>Row {report.verdict.decision_row} of 4, first match wins</dd>
          <dt>Public suffix list</dt>
          <dd>{versions.public_suffix_list}</dd>
          <dt>Lookalike characters</dt>
          <dd>{versions.confusables}</dd>
          <dt>Link shortener list</dt>
          <dd>{versions.shortening_hosts}</dd>
          <dt>Brand list</dt>
          <dd>{versions.brands}</dd>
          <dt>Suffix watchlist</dt>
          <dd>{versions.suffix_watchlist}</dd>
          <dt>Report</dt>
          <dd>{report.report_id}</dd>
        </dl>
      </Panel>
    </div>
  );
}
