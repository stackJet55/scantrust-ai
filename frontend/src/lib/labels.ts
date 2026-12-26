/** Plain words for API codes. Records are typed so a new code fails the type check. */
import type {
  CandidateType,
  CheckStatus,
  CheckType,
  Evidence,
  FindingKind,
  Report,
  RuleStatus,
  StopReason,
  Verdict,
} from "@/api/types";
import type { Symbol } from "@/components/ModuleMark";
import { plural } from "./utils";

export const VERDICT: Record<Verdict, { symbol: Symbol; band: string }> = {
  "High risk": { symbol: "risk", band: "bg-risk text-white on-dark" },
  Suspicious: { symbol: "warning", band: "bg-tape text-ink-deep" },
  Inconclusive: { symbol: "question", band: "bg-unknown text-white on-dark" },
  "No strong warning observed": { symbol: "ring", band: "bg-calm text-white on-dark" },
};

export const CANDIDATE: Record<CandidateType, string> = {
  web_url: "Web address",
  payment: "Payment",
  contact: "Contact details",
  wifi: "Wi-Fi login",
  text: "Text",
  other_link: "Other link",
  unreadable: "Unreadable",
};

export const CHECK: Record<CheckType, string> = {
  local_inspection: "Address inspection",
  dns_resolution: "Name lookup",
  destination_contact: "Website contact",
  registration: "Registration lookup",
  reputation: "Reputation lookup",
};

export const CHECK_STATUS: Record<CheckStatus, string> = {
  pending: "Waiting",
  running: "Running",
  completed: "Done",
  unavailable: "Unavailable",
  policy_blocked: "Blocked for safety",
  probe_refused: "Refused by the site",
  declined: "You declined",
  timed_out: "Timed out",
  quota_exhausted: "Limit reached",
  not_applicable: "Not applicable",
};

export const checkStatus = (status: string) =>
  CHECK_STATUS[status as CheckStatus] ?? status.replaceAll("_", " ");

export const RULE_STATUS: Record<RuleStatus, string> = {
  matched: "Matched",
  not_matched: "Checked, not matched",
  not_assessed: "Not assessed",
  not_applicable: "Not applicable",
};

export const FINDING: Record<FindingKind, string> = {
  corroborated_detection: "Confirmed by independent sources",
  unresolved_detection: "Reported, not confirmed",
  rule_match: "Warning sign",
  historical_detection: "Old report, not counted",
  source_unavailable: "Could not be checked",
};

export const ESSENTIAL: Record<Report["coverage"]["checks"][number]["check"], string> = {
  local_inspection: "Address inspected",
  destination_resolution: "Final address confirmed",
  final_url_reputation: "Final address looked up in a reputation source",
};

export const STOP_REASON: Record<StopReason, string> = {
  all_questions_resolved: "Every question was answered or marked as unanswerable.",
  no_permitted_action: "No other permitted check could improve the result.",
  deadline_exceeded: "The time limit was reached. Finished checks were kept.",
  cancelled: "You stopped the scan. Finished checks were kept.",
  coordination_failure: "The scan hit a problem. Finished checks were kept.",
};

export const ACCESS: Record<Report["accessibility"]["state"], string> = {
  accessible: "The page answered normally",
  refused: "The site answered but refused access",
  not_found: "The site answered, but this page does not exist",
  client_error: "The site answered with an error",
  server_error: "The site answered with a server error",
  unknown: "The page's response is unknown",
};

const CAPABILITY: Record<string, string> = {
  input_processing: "Reading codes and addresses",
  report_generation: "Building reports",
  reference_data: "Reference lists",
};

export const capability = (name: string) =>
  CAPABILITY[name] ?? CHECK[name as CheckType] ?? name.replaceAll("_", " ");

export const sourceName = (id: string | null, providers: Record<string, string>) =>
  id === null || id === "local" ? "QRShield" : (providers[id] ?? id);

const dateTime = new Intl.DateTimeFormat("en", { dateStyle: "medium", timeStyle: "short" });
const date = new Intl.DateTimeFormat("en", { dateStyle: "medium", timeZone: "UTC" });
export const formatTime = (value: string) => dateTime.format(new Date(value));

/** The observed facts in one evidence record. */
export function observed(value: Evidence["value"]): string[] {
  if (!value) return [];
  switch (value.kind) {
    case "url_features":
      return [
        value.registrable_domain
          ? `Controlled through ${value.registrable_domain}`
          : value.is_ip
            ? "Uses a network address instead of a name"
            : "The controlling domain could not be identified",
        value.scheme === "https" ? "Encrypted connection (HTTPS)" : "Unencrypted connection (HTTP)",
        plural(value.length, "character"),
        ...(value.unicode_host === value.host ? [] : [`Displayed as ${value.unicode_host}`]),
        ...value.nested_urls.map((n) => `Contains another address: ${n.nested_host}`),
        ...(value.brand_hits ?? []).map((b) => `Mentions ${b.brand} in the ${b.location}`),
        ...(value.lookalikes ?? []).map((l) => `“${l.label}” looks like ${l.brand}`),
      ];
    case "dns":
      return [`Network address: ${value.addresses.join(", ")}`];
    case "certificate":
      return [
        value.valid
          ? "Certificate is valid"
          : `Certificate failed${value.failure ? `: ${value.failure.replaceAll("_", " ")}` : ""}`,
      ];
    case "http_response":
      return [
        `Response code ${value.status_code}`,
        ...(value.security_headers.length
          ? [`Security headers: ${value.security_headers.join(", ")}`]
          : []),
      ];
    case "registration":
      return [
        `Registered ${date.format(new Date(value.registered_at))}`,
        ...(value.registrar ? [`Registrar: ${value.registrar}`] : []),
      ];
    case "reputation":
      return [
        value.result === "detection"
          ? `Reported as ${value.category ?? "harmful"}`
          : "No known match. This does not mean the address is safe.",
      ];
  }
}
