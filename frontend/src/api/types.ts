/** Short names for the generated API types. Run `npm run api:types` after a contract change. */
import type { components } from "./schema";

type Schemas = components["schemas"];

export type Health = Schemas["Health"];
export type Preview = Schemas["Preview"];
export type Candidate = Schemas["Candidate"];
export type CandidateType = Schemas["CandidateType"];
export type DisclosureOption = Schemas["DisclosureOption"];
export type DisclosureDecision = Schemas["DisclosureDecision"];
export type InvestigationView = Schemas["InvestigationView"];
export type InvestigationStarted = Schemas["InvestigationStarted"];
export type PendingConsent = Schemas["PendingConsent"];
export type Action = Schemas["Action"];
export type CheckType = Schemas["CheckType"];
export type CheckStatus = Schemas["CheckStatus"];
export type Report = Schemas["Report"];
export type Finding = Schemas["Finding"];
export type FindingKind = Schemas["FindingKind"];
export type Evidence = Schemas["Evidence"];
export type RuleOutcome = Schemas["RuleOutcome"];
export type RuleStatus = Schemas["RuleStatus"];
export type StopReason = Schemas["StopReason"];
export type TargetView = Schemas["TargetView"];
export type Verdict = Schemas["Verdict"];
export type SessionCreated = Schemas["SessionCreated"];
export type StartRequest = Schemas["StartInvestigationRequest"];
export type ConsentRequest = Schemas["ConsentRequest"];
export type ErrorResponse = Schemas["ErrorResponse"];
