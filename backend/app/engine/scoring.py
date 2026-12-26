"""The 15 rules of Policy P1.1 and the score (FRD sections 5 and 8)."""

from collections.abc import Callable
from datetime import datetime

from app.contracts.actions import CheckType
from app.contracts.evidence import (
    CertificateResult,
    Evidence,
    RegistrationResult,
    TargetScope,
    UrlFeatures,
)
from app.contracts.inputs import Target
from app.contracts.reports import RuleOutcome, RuleStatus, RuleTargetResult, Score
from app.engine.facts import (
    Chain,
    current_reputation,
    features_by_target,
    is_current,
    is_detection,
)
from app.policy.loader import Policy

MATCHED, NOT_MATCHED = RuleStatus.MATCHED, RuleStatus.NOT_MATCHED
NOT_ASSESSED, NOT_APPLICABLE = RuleStatus.NOT_ASSESSED, RuleStatus.NOT_APPLICABLE

# status, observed value, reason
Judgement = tuple[RuleStatus, str | None, str]


def _over(value: int, limit: int, noun: str) -> Judgement:
    if value > limit:
        return MATCHED, str(value), f"{value} {noun}, more than {limit}."
    return NOT_MATCHED, str(value), f"{value} {noun}, within the limit of {limit}."


def _url_rules(policy: Policy) -> dict[str, tuple[str, Callable[[UrlFeatures], Judgement]]]:
    """Rules that need only local inspection: criterion text and a judgement."""
    limits, lists = policy.thresholds, policy.lists

    def ip_host(f: UrlFeatures) -> Judgement:
        if f.is_ip:
            return MATCHED, f.host, "The host is a numeric address instead of a name."
        return NOT_MATCHED, f.host, "The host is a name."

    def subdomains(f: UrlFeatures) -> Judgement:
        if f.is_ip:
            return NOT_APPLICABLE, None, "A numeric address has no subdomains."
        if f.subdomain_labels is None:
            return NOT_ASSESSED, None, "The registrable domain could not be determined."
        return _over(f.subdomain_labels, limits.subdomain_labels_over, "subdomain levels")

    def digits_hyphens(f: UrlFeatures) -> Judgement:
        seen = f"{f.host_digits} digits, {f.host_hyphens} hyphens"
        over = f.host_digits > limits.host_digits_over or f.host_hyphens > limits.host_hyphens_over
        return (MATCHED if over else NOT_MATCHED), seen, f"The host has {seen}."

    def watchlist(f: UrlFeatures) -> Judgement:
        if not lists.suffix_watchlist:
            return NOT_ASSESSED, f.suffix, "The suffix watchlist is empty in this policy."
        if f.is_ip:
            return NOT_APPLICABLE, None, "A numeric address has no suffix."
        if f.suffix is None:
            return NOT_ASSESSED, None, "The suffix could not be determined."
        listed = f.suffix in lists.suffix_watchlist
        words = "is" if listed else "is not"
        return (
            MATCHED if listed else NOT_MATCHED,
            f.suffix,
            f"The suffix {words} on the watchlist.",
        )

    def nested(f: UrlFeatures) -> Judgement:
        if not f.nested_urls:
            return NOT_MATCHED, None, "No qualifying web address is nested in the query."
        seen = ", ".join(f"{n.parameter} → {n.nested_host}" for n in f.nested_urls)
        return MATCHED, seen, "A query value contains another web address. This can be legitimate."

    def shortener(f: UrlFeatures) -> Judgement:
        if f.host in lists.shortening_hosts:
            return MATCHED, f.host, "A shortening service hides the real destination."
        return NOT_MATCHED, f.host, "The host is not a listed shortening service."

    def brand(f: UrlFeatures) -> Judgement:
        if f.brand_hits is None:
            return NOT_ASSESSED, None, "The suffix data needed for this comparison is unavailable."
        if not f.brand_hits:
            return NOT_MATCHED, None, "No listed brand appears outside its own domain."
        seen = ", ".join(f"{h.brand} in {h.location}" for h in f.brand_hits)
        return MATCHED, seen, "A brand name appears on a domain not recognized for that brand."

    def http(f: UrlFeatures) -> Judgement:
        if f.scheme == "https":
            return NOT_APPLICABLE, "https", "The address uses HTTPS."
        return MATCHED, "http", "The connection is not encrypted."

    def lookalike(f: UrlFeatures) -> Judgement:
        if f.is_ip:
            return NOT_APPLICABLE, None, "A numeric address has no name to compare."
        if f.lookalikes is None:
            return NOT_ASSESSED, None, "The data needed for this comparison is unavailable."
        if not f.lookalikes:
            return NOT_MATCHED, f.unicode_host, "No host label looks like a listed brand."
        seen = ", ".join(f"{h.label} resembles {h.brand}" for h in f.lookalikes)
        return MATCHED, seen, "A host label uses characters that look like a brand name."

    return {
        "R-01": (
            f"Original address longer than {limits.url_length_over} characters",
            lambda f: _over(f.length, limits.url_length_over, "characters"),
        ),
        "R-02": ("Host is a literal network address", ip_host),
        "R-03": (
            f"More than {limits.subdomain_labels_over} labels before the registrable domain",
            subdomains,
        ),
        "R-04": (
            f"More than {limits.host_digits_over} digits or {limits.host_hyphens_over} hyphens",
            digits_hyphens,
        ),
        "R-05": ("Suffix appears on the watchlist", watchlist),
        "R-06": (
            "Query value is an http(s) address and has a known key or percent encoding",
            nested,
        ),
        "R-07": ("Host equals a listed shortening service", shortener),
        "R-10": ("Brand token in path or subdomain outside its recognized domains", brand),
        "R-11": ("Address uses http", http),
        "R-15": ("UTS #39 skeleton of a host label equals that of a brand", lookalike),
    }


def _registration_dates(
    domain_id: str, evidence: list[Evidence], now: datetime, policy: Policy
) -> list[Evidence]:
    return [
        e
        for e in evidence
        if e.target_id == domain_id
        and isinstance(e.value, RegistrationResult)
        and is_current(e, now, policy)
    ]


def _age_results(
    targets: list[Target], evidence: list[Evidence], now: datetime, policy: Policy
) -> dict[str, list[RuleTargetResult]]:
    young = policy.thresholds.young_domain_days_under
    recent = policy.thresholds.recent_domain_days_through
    results: dict[str, list[RuleTargetResult]] = {"R-08": [], "R-09": []}
    for target in (t for t in targets if t.scope == TargetScope.DOMAIN):
        records = _registration_dates(target.target_id, evidence, now, policy)
        dates = {e.value.registered_at for e in records}
        age = (now - next(iter(dates))).days if len(dates) == 1 else None
        for rule_id in results:
            if age is None or age < 0:
                contradictory = len(dates) > 1 or age is not None
                status, observed = NOT_ASSESSED, None
                reason = (
                    "The registration dates contradict each other or lie in the future."
                    if contradictory
                    else "The registration date is unknown. An unknown age is not a new domain."
                )
            else:
                hit = age < young if rule_id == "R-08" else young <= age <= recent
                status, observed = (MATCHED if hit else NOT_MATCHED), f"{age} days"
                reason = f"The domain was registered {age} days before this analysis."
            results[rule_id].append(
                RuleTargetResult(
                    target_id=target.target_id,
                    masked_target=target.masked,
                    status=status,
                    observed=observed,
                    reason=reason,
                    sources=sorted({e.source for e in records}),
                    evidence_ids=[e.evidence_id for e in records],
                )
            )
    return results


def _redirect_result(chain: Chain, selected: Target, policy: Policy) -> RuleTargetResult:
    count, limit = len(chain.transitions), policy.thresholds.redirects_over
    status, observed, reason = _over(count, limit, "observed redirects")
    if status == NOT_MATCHED and chain.stop != "confirmed":
        status = NOT_ASSESSED
        reason = f"The redirect trail is incomplete. {count} redirects were observed."
    return RuleTargetResult(
        target_id=selected.target_id,
        masked_target=selected.masked,
        status=status,
        observed=observed,
        reason=reason,
        sources=["redirect_trail"] if chain.evidence_ids else [],
        evidence_ids=chain.evidence_ids,
    )


def _certificate_results(targets: list[Target], evidence: list[Evidence]) -> list[RuleTargetResult]:
    results = []
    for target in targets:
        found = [
            e
            for e in evidence
            if e.target_id == target.target_id and isinstance(e.value, CertificateResult)
        ]
        if target.value.startswith("http:"):
            judged = NOT_APPLICABLE, None, "Certificates apply only to HTTPS."
        elif not found:
            judged = NOT_ASSESSED, None, "No certificate check was completed for this address."
        elif all(e.value.valid for e in found):
            judged = NOT_MATCHED, "valid", "The certificate is valid. This is not proof of safety."
        else:
            failure = next(e.value.failure for e in found if not e.value.valid)
            judged = MATCHED, failure, f"Certificate validation failed: {failure}."
        results.append(_result(target, judged, found))
    return results


def _reputation_results(
    targets: list[Target], evidence: list[Evidence], now: datetime, policy: Policy
) -> list[RuleTargetResult]:
    usable = current_reputation(evidence, now, policy)
    results = []
    for target in targets:
        attempted = [
            e
            for e in evidence
            if e.target_id == target.target_id and e.check == CheckType.REPUTATION
        ]
        if not attempted:
            continue
        found = [e for e in usable if e.target_id == target.target_id]
        detections = [e for e in found if is_detection(e)]
        if detections:
            count = len(detections)
            judged = MATCHED, f"{count} detection(s)", "A reputation source reports a detection."
        elif found:
            judged = NOT_MATCHED, "no known match", "No known match. This is not proof of safety."
        else:
            judged = NOT_ASSESSED, None, "No current reputation result is available."
        results.append(_result(target, judged, detections or found))
    return results


def _result(target: Target, judged: Judgement, evidence: list[Evidence]) -> RuleTargetResult:
    status, observed, reason = judged
    return RuleTargetResult(
        target_id=target.target_id,
        masked_target=target.masked,
        status=status,
        observed=observed,
        reason=reason,
        sources=sorted({e.source for e in evidence}),
        evidence_ids=[e.evidence_id for e in evidence],
    )


def _combine(results: list[RuleTargetResult], empty_reason: str) -> tuple[RuleStatus, str]:
    """A gap on any target outranks a non-match, so missing data never looks clean."""
    for status in (MATCHED, NOT_ASSESSED, NOT_MATCHED, NOT_APPLICABLE):
        for result in results:
            if result.status == status:
                return status, result.reason
    return NOT_ASSESSED, empty_reason


def evaluate_rules(
    targets: list[Target],
    evidence: list[Evidence],
    chain: Chain,
    now: datetime,
    policy: Policy,
) -> list[RuleOutcome]:
    urls = [t for t in targets if t.scope == TargetScope.URL]
    selected = next(t for t in urls if t.target_id == chain_start(chain))
    features = features_by_target(evidence)
    results: dict[str, list[RuleTargetResult]] = {}
    criteria: dict[str, str] = {
        "R-08": f"Registered under {policy.thresholds.young_domain_days_under} days ago",
        "R-09": (
            f"Registered {policy.thresholds.young_domain_days_under} to "
            f"{policy.thresholds.recent_domain_days_through} days ago"
        ),
        "R-12": f"More than {policy.thresholds.redirects_over} observed redirects",
        "R-13": "Certificate validation fails on an HTTPS address",
        "R-14": "A current reputation result reports a detection",
    }
    for rule_id, (criterion, judge) in _url_rules(policy).items():
        criteria[rule_id] = criterion
        results[rule_id] = [
            _result(t, judge(features[t.target_id][1]), [features[t.target_id][0]])
            if t.target_id in features
            else _result(t, (NOT_ASSESSED, None, "Local inspection did not complete."), [])
            for t in urls
        ]
    results |= _age_results(targets, evidence, now, policy)
    results["R-12"] = [_redirect_result(chain, selected, policy)]
    results["R-13"] = _certificate_results(urls, evidence)
    results["R-14"] = _reputation_results(targets, evidence, now, policy)

    has_domain = any(t.scope == TargetScope.DOMAIN for t in targets)
    outcomes = []
    for rule_id, definition in sorted(policy.rules.items()):
        status, reason = _combine(results[rule_id], "No evidence was collected for this rule.")
        if rule_id in {"R-08", "R-09"} and not has_domain and features:
            status, reason = NOT_APPLICABLE, "The address has no registrable domain."
        contribution = definition.points if status == MATCHED else 0
        if rule_id == "R-09" and outcomes[-1].status == MATCHED and contribution:
            contribution = 0
            reason += " Only the higher domain-age contribution (R-08) is counted."
        outcomes.append(
            RuleOutcome(
                rule_id=rule_id,
                title=definition.title,
                status=status,
                points=definition.points,
                contribution=contribution,
                criterion=criteria[rule_id],
                reason=reason,
                targets=results[rule_id],
            )
        )
    return outcomes


def chain_start(chain: Chain) -> str:
    return chain.transitions[0].source_id if chain.transitions else chain.head_id


def calculate_score(outcomes: list[RuleOutcome], policy: Policy) -> Score | None:
    """None means no rule had usable evidence. That is different from zero points."""
    usable = any(
        status in (MATCHED, NOT_MATCHED)
        for outcome in outcomes
        for status in [outcome.status, *(t.status for t in outcome.targets)]
    )
    if not usable:
        return None
    raw = sum(o.contribution for o in outcomes)
    return Score(raw=raw, capped=min(raw, policy.thresholds.score_cap))
