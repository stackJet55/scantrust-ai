"""Assemble the report from stored evidence. Building it never runs a check."""

import logging
from datetime import datetime

from app.contracts.actions import CheckStatus, CheckType
from app.contracts.evidence import (
    CertificateResult,
    Evidence,
    HttpResponse,
    RegistrationResult,
    TargetScope,
)
from app.contracts.inputs import Target, TargetView
from app.contracts.records import InvestigationRecord
from app.contracts.reports import (
    Accessibility,
    Coverage,
    Finding,
    FindingKind,
    GuidanceCode,
    GuidanceItem,
    InvestigationStatus,
    MissingCheck,
    Question,
    RedirectHop,
    ReferenceVersions,
    Report,
    RuleOutcome,
    RuleStatus,
    Score,
    StopReason,
    VerdictDecision,
)
from app.engine.coverage import assess_coverage
from app.engine.facts import (
    Chain,
    Detections,
    build_chain,
    classify_detections,
    current_reputation,
    features_by_target,
    is_detection,
)
from app.engine.scoring import calculate_score, evaluate_rules
from app.engine.verdict import decide_verdict
from app.security.redaction import describe_error
from app.services.events import FAULTS

log = logging.getLogger(__name__)

_ESSENTIAL_CHECKS = {
    "local_inspection": CheckType.LOCAL_INSPECTION,
    "destination_resolution": CheckType.DESTINATION,
    "final_url_reputation": CheckType.REPUTATION,
}
_ORDER = [
    FindingKind.CORROBORATED_DETECTION,
    FindingKind.UNRESOLVED_DETECTION,
    FindingKind.RULE_MATCH,
    FindingKind.HISTORICAL_DETECTION,
    FindingKind.SOURCE_UNAVAILABLE,
]


def view(target: Target) -> TargetView:
    return TargetView(
        target_id=target.target_id,
        scope=target.scope,
        masked=target.masked,
        host=target.host,
        registrable_domain=target.registrable_domain,
    )


def finalize(record: InvestigationRecord, now: datetime, stop: StopReason) -> None:
    """Close open work and attach a report. Only a failure here ends in FAILED."""
    for action in record.actions:
        if action.status in (CheckStatus.PENDING, CheckStatus.RUNNING):
            timed_out = stop == StopReason.DEADLINE
            action.status = CheckStatus.TIMED_OUT if timed_out else CheckStatus.UNAVAILABLE
            action.ended_at = now
            action.outcome = "The investigation ended before this check finished."
    record.stop_reason = stop
    record.pending_consent = None
    try:
        record.report = build_report(record, now, stop)
    except Exception as error:
        log.error("report_failed id=%s error=%s", record.investigation_id, describe_error(error))
        record.status = InvestigationStatus.FAILED
        return
    record.status = (
        InvestigationStatus.CANCELLED
        if stop == StopReason.CANCELLED
        else InvestigationStatus.COMPLETED
    )


def build_report(record: InvestigationRecord, now: datetime, stop: StopReason) -> Report:
    policy = record.policy
    evidence = [
        e.model_copy(deep=True)
        for e in record.evidence
        if e.investigation_id == record.investigation_id
    ]
    chain = build_chain(evidence, record.selected_target_id, policy)
    rules = evaluate_rules(record.targets, evidence, chain, now, policy)
    score = calculate_score(rules, policy)
    coverage = assess_coverage(evidence, chain, now, policy)
    detections = classify_detections(evidence, now, policy)
    missing = _missing_checks(record, evidence, coverage)
    _link_rules(evidence, rules)

    def seen(target_id: str | None) -> TargetView | None:
        return view(record.target(target_id)) if target_id else None

    simulated = any(e.simulated for e in evidence)
    decision = decide_verdict(
        has_corroborated=bool(detections.corroborated),
        has_unresolved=bool(detections.unresolved),
        score=score,
        coverage=coverage,
        policy=policy,
    )
    return Report(
        report_id="rpt-" + record.investigation_id.removeprefix("inv-"),
        investigation_id=record.investigation_id,
        input_type=record.input_type,
        submitted_at=record.submitted_at,
        analysis_time=now,
        interrupted=stop == StopReason.CANCELLED,
        stop_reason=stop,
        contains_simulated_evidence=simulated,
        verdict=decision,
        score=score,
        coverage=coverage,
        original=view(record.target(record.selected_target_id)),
        final=seen(chain.final_id),
        last_confirmed=seen(chain.last_confirmed_id),
        redirects=[
            RedirectHop(
                index=number,
                source=view(record.target(hop.source_id)),
                status_code=hop.status_code,
                destination=view(record.target(hop.destination_id)),
                evidence_id=hop.evidence_id,
            )
            for number, hop in enumerate(chain.transitions, 1)
        ],
        resolution=chain.reason,
        accessibility=_accessibility(chain),
        policy_blocks=[m for m in missing if m.status == CheckStatus.POLICY_BLOCKED],
        guidance=_guidance(record, evidence, chain, decision),
        findings=_findings(record, evidence, rules, detections),
        rules=rules,
        not_assessed_rules=[r.rule_id for r in rules if r.status == RuleStatus.NOT_ASSESSED],
        missing_checks=missing,
        questions=_questions(evidence, chain, score, detections, missing, record, now),
        targets=[view(t) for t in record.targets],
        actions=[a.model_copy(deep=True) for a in record.actions],
        evidence=evidence,
        consents=record.consents,
        limitations=_limitations(simulated, stop),
        policy_version=policy.version,
        reference_versions=ReferenceVersions(
            public_suffix_list=policy.references.public_suffix_list.version,
            confusables=policy.references.confusables.version,
            shortening_hosts=policy.version,
            brands=policy.version,
            suffix_watchlist=policy.version,
        ),
    )


def _link_rules(evidence: list[Evidence], rules: list[RuleOutcome]) -> None:
    by_id = {e.evidence_id: e for e in evidence}
    for rule in rules:
        for result in rule.targets:
            if result.status == RuleStatus.MATCHED:
                for evidence_id in result.evidence_ids:
                    by_id[evidence_id].rule_contributions[rule.rule_id] = rule.contribution


def _failures(evidence: list[Evidence]) -> list[Evidence]:
    """Checks that never produced a value, once per target and source."""
    # A certificate alone is no substitute for the response that never came.
    answered = {
        (e.target_id, e.check, e.source)
        for e in evidence
        if e.value is not None and not isinstance(e.value, CertificateResult)
    }
    latest = {
        (e.target_id, e.check, e.source): e
        for e in evidence
        if e.value is None and (e.target_id, e.check, e.source) not in answered
    }
    return list(latest.values())


def _missing_checks(
    record: InvestigationRecord, evidence: list[Evidence], coverage: Coverage
) -> list[MissingCheck]:
    missing = [
        MissingCheck(
            check=e.check,
            provider_id=e.source if e.check != CheckType.LOCAL_INSPECTION else None,
            masked_target=record.target(e.target_id).masked,
            status=e.status,
            reason=e.reason,
        )
        for e in _failures(evidence)
    ]
    listed = {m.check for m in missing}
    selected = record.target(record.selected_target_id).masked
    for essential in coverage.checks:
        check = _ESSENTIAL_CHECKS[essential.check]
        if not essential.satisfied and check not in listed:
            missing.append(
                MissingCheck(
                    check=check,
                    provider_id=None,
                    masked_target=selected,
                    status=CheckStatus.UNAVAILABLE,
                    reason=essential.reason,
                )
            )
    return missing


def _findings(
    record: InvestigationRecord,
    evidence: list[Evidence],
    rules: list[RuleOutcome],
    detections: Detections,
) -> list[Finding]:
    findings = []
    remaining = next(r.contribution for r in rules if r.rule_id == "R-14")
    groups = [(FindingKind.CORROBORATED_DETECTION, detections.corroborated)]
    groups += [(FindingKind.UNRESOLVED_DETECTION, detections.unresolved)]
    for kind, by_target in groups:
        for target_id, items in by_target.items():
            target = record.target(target_id)
            what = "exact address" if target.scope == TargetScope.URL else f"{target.scope} only"
            confirmed = kind == FindingKind.CORROBORATED_DETECTION
            findings.append(
                Finding(
                    kind=kind,
                    title="Reported as harmful by independent sources"
                    if confirmed
                    else "Reported as harmful, not independently confirmed",
                    explanation=f"Current detection for the {what}."
                    + ("" if confirmed else " A no-match from another source does not cancel it."),
                    rule_id="R-14",
                    # R-14 counts once, so its points appear on one finding only.
                    contribution=remaining,
                    masked_targets=[target.masked],
                    sources=sorted(e.source for e in items),
                    evidence_ids=[e.evidence_id for e in items],
                )
            )
            remaining = 0
    for rule in rules:
        if rule.status == RuleStatus.MATCHED and rule.rule_id != "R-14":
            hits = [t for t in rule.targets if t.status == RuleStatus.MATCHED]
            findings.append(
                Finding(
                    kind=FindingKind.RULE_MATCH,
                    title=rule.title,
                    explanation=rule.reason,
                    rule_id=rule.rule_id,
                    contribution=rule.contribution,
                    masked_targets=[h.masked_target for h in hits],
                    sources=sorted({s for h in hits for s in h.sources}),
                    evidence_ids=[e for h in hits for e in h.evidence_ids],
                )
            )
    merged: dict[tuple, Finding] = {}
    old = "This detection is too old to affect the score or the verdict."
    notes = [
        (FindingKind.HISTORICAL_DETECTION, "Older report, not counted", old, item)
        for item in detections.historical
    ]
    notes += [
        (
            FindingKind.SOURCE_UNAVAILABLE,
            f"Check not completed: {item.check.replace('_', ' ')}",
            item.reason,
            item,
        )
        for item in _failures(evidence)
    ]
    for kind, title, explanation, item in notes:
        # The same news about the same address is told once, naming every source.
        masked = record.target(item.target_id).masked
        finding = merged.setdefault(
            (kind, title, explanation, masked),
            Finding(kind=kind, title=title, explanation=explanation, masked_targets=[masked]),
        )
        finding.sources = sorted({*finding.sources, item.source})
        finding.evidence_ids.append(item.evidence_id)
    findings += merged.values()
    findings.sort(
        key=lambda f: (_ORDER.index(f.kind), -f.contribution, f.rule_id or "", f.evidence_ids)
    )
    return findings


_NEXT_STEPS = {
    GuidanceCode.INVALID_CERTIFICATE: "Do not type anything on this site. Its certificate is not "
    "valid, so someone else could be answering in its place.",
    GuidanceCode.BLOCKED_DESTINATION: "Do not open this address. It points somewhere a public "
    "website would not be, so it was not contacted.",
    GuidanceCode.ALLOW_CHECK: "Scan again and allow the declined checks if you want them included.",
    GuidanceCode.TRY_LATER: "Scan again later. A source did not answer, or has no requests left.",
}
_TEMPORARY = {CheckStatus.TIMED_OUT, CheckStatus.QUOTA_EXHAUSTED}


def _next_step(item: Evidence) -> GuidanceCode | None:
    if isinstance(item.value, CertificateResult) and not item.value.valid:
        return GuidanceCode.INVALID_CERTIFICATE
    if item.value is not None:
        return None
    if item.status == CheckStatus.POLICY_BLOCKED:
        return GuidanceCode.BLOCKED_DESTINATION
    if item.status == CheckStatus.DECLINED:
        return GuidanceCode.ALLOW_CHECK
    if item.status in _TEMPORARY or item.reason_code in FAULTS:
        return GuidanceCode.TRY_LATER
    return None


def _guidance(
    record: InvestigationRecord, evidence: list[Evidence], chain: Chain, decision: VerdictDecision
) -> list[GuidanceItem]:
    """One entry per kind of advice and address, however many observations support it."""
    subject = record.target(chain.final_id or chain.last_confirmed_id or record.selected_target_id)
    items = {
        (GuidanceCode.VERDICT, subject.masked): GuidanceItem(
            code=GuidanceCode.VERDICT, text=decision.guidance, masked_target=subject.masked
        )
    }
    # A failure that a retry or another attempt made good needs no advice.
    failed = {e.evidence_id for e in _failures(evidence)}
    for item in evidence:
        code = _next_step(item)
        if code is None or (item.value is None and item.evidence_id not in failed):
            continue
        masked = record.target(item.target_id).masked
        entry = items.setdefault(
            (code, masked),
            GuidanceItem(code=code, text=_NEXT_STEPS[code], masked_target=masked),
        )
        entry.evidence_ids.append(item.evidence_id)
    # Targets are numbered as the trail finds them, so the order of the checks does not matter.
    order, found = list(GuidanceCode), [t.masked for t in record.targets]
    return sorted(items.values(), key=lambda i: (order.index(i.code), found.index(i.masked_target)))


def _accessibility(chain: Chain) -> Accessibility:
    response = chain.final_evidence.value if chain.final_evidence else None
    if not isinstance(response, HttpResponse):
        return Accessibility(state="unknown")
    code = response.status_code
    if code in (401, 403, 429):
        state = "refused"
    elif code == 404:
        state = "not_found"
    elif code >= 500:
        state = "server_error"
    elif code >= 400:
        state = "client_error"
    else:
        state = "accessible"
    return Accessibility(state=state, status_code=code)


def _questions(
    evidence: list[Evidence],
    chain: Chain,
    score: Score | None,
    detections: Detections,
    missing: list[MissingCheck],
    record: InvestigationRecord,
    now: datetime,
) -> list[Question]:
    """The section 4 questions. Each is answered, or unanswerable with a reason."""
    local = features_by_target(evidence).get(record.selected_target_id)
    dates = [e for e in evidence if isinstance(e.value, RegistrationResult)]
    connections = [e for e in evidence if isinstance(e.value, CertificateResult | HttpResponse)]
    reputation = current_reputation(evidence, now, record.policy)
    found = [e for e in reputation if is_detection(e)]

    def ask(key: str, text: str, ok: object, yes: str, no: str, items: list[Evidence]) -> Question:
        return Question(
            question_id=key,
            text=text,
            status="answered" if ok else "unanswerable",
            reason=yes if ok else no,
            evidence_ids=[e.evidence_id for e in items],
        )

    if detections.unresolved:
        conflict = any(
            not is_detection(e) and e.target_id in detections.unresolved for e in reputation
        )
        agreement = (
            "Sources disagree. The detection stands."
            if conflict
            else "No second independent source confirms the detection."
        )
    elif found:
        agreement = "Independent sources agree."
    else:
        agreement = "There is no current detection to confirm."
    return [
        ask("target", "What is the parsed target?", local, "The address was parsed.",
            "Local inspection did not complete.", [local[0]] if local else []),
        Question(
            question_id="destination",
            text="Is the final destination confirmed?",
            status="answered" if chain.final_id else "unanswerable",
            reason=chain.reason,
            evidence_ids=chain.evidence_ids,
        ),
        ask("registration", "When were the observed domains registered?", dates,
            "A registration date was found for at least one domain.",
            "No registration date is available.", dates),
        ask("connection", "What do the observed connections show?", connections,
            "At least one connection was observed.", "No connection was made.", connections),
        ask("reputation", "What do reputation sources report?", reputation,
            "At least one current result was returned.",
            "No current reputation result is available.", reputation),
        ask("rules", "Which rule conditions match?", score is not None,
            "Every rule with evidence was evaluated.", "No rule had usable evidence.", []),
        ask("corroboration", "Are detections corroborated or conflicting?",
            reputation and not detections.unresolved, agreement,
            agreement if reputation else "No current reputation result is available.", found),
        ask("gaps", "Which checks remain unavailable?", True,
            f"{len(missing)} checks are listed as missing." if missing else "None.", "", []),
    ]  # fmt: skip


def _limitations(simulated: bool, stop: StopReason) -> list[str]:
    notes = [
        "This report cannot certify that a site is safe or who owns it.",
        "The score is an uncalibrated indicator. It is not a probability.",
        "Only HTTP redirects are followed. Redirects made by scripts or shown only to some "
        "visitors can remain unseen.",
    ]
    if simulated:
        notes.insert(0, "Test data: some evidence in this report is simulated.")
    if stop == StopReason.CANCELLED:
        notes.insert(0, "The scan was cancelled. Only checks finished before that are included.")
    if stop == StopReason.DEADLINE:
        notes.insert(0, "The time limit was reached. Unfinished checks are listed as missing.")
    if stop == StopReason.COORDINATION_FAILURE:
        notes.insert(0, "The scan stopped early because of an internal problem.")
    return notes
