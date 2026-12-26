"""Read-only views over the evidence, shared by the planner and the policy engine."""

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from app.contracts.actions import CheckStatus, CheckType
from app.contracts.evidence import (
    Evidence,
    HttpResponse,
    ReputationResult,
    TargetScope,
    UrlFeatures,
)
from app.policy.loader import Policy


@dataclass(frozen=True)
class Transition:
    source_id: str
    status_code: int
    destination_id: str
    evidence_id: str


@dataclass
class Chain:
    """Redirects rebuilt from single-step responses, starting at the selected target."""

    head_id: str
    transitions: list[Transition] = field(default_factory=list)
    final_id: str | None = None
    last_confirmed_id: str | None = None
    final_evidence: Evidence | None = None
    # None while the head has not been contacted. "confirmed" is the only successful end.
    stop: str | None = None
    reason: str = "The destination was not contacted."
    evidence_ids: list[str] = field(default_factory=list)


def _step(evidence: list[Evidence], target_id: str) -> Evidence | None:
    """Latest real response for a target, or else the latest failure."""
    steps = [
        e
        for e in evidence
        if e.target_id == target_id
        and e.check == CheckType.DESTINATION
        and (isinstance(e.value, HttpResponse) or e.value is None)
    ]
    answered = [e for e in steps if e.value is not None]
    return (answered or steps or [None])[-1]


def build_chain(evidence: list[Evidence], selected_id: str, policy: Policy) -> Chain:
    chain = Chain(head_id=selected_id)
    seen = {selected_id}
    while True:
        step = _step(evidence, chain.head_id)
        if step is None:
            return chain
        chain.evidence_ids.append(step.evidence_id)
        response = step.value
        if not isinstance(response, HttpResponse):
            chain.stop = step.reason_code or step.status.value
            chain.reason = step.reason
            return chain
        chain.last_confirmed_id = chain.head_id
        if not response.is_redirect:
            chain.stop, chain.final_id, chain.final_evidence = "confirmed", chain.head_id, step
            chain.reason = "The final address answered directly."
            return chain
        following = response.location_target_id
        if following is None:
            chain.stop, chain.reason = "unusable_location", step.reason
            return chain
        if len(chain.transitions) >= policy.limits.max_redirects:
            chain.stop = "redirect_limit"
            chain.reason = f"More than {policy.limits.max_redirects} redirects. The trail stopped."
            return chain
        chain.transitions.append(
            Transition(chain.head_id, response.status_code, following, step.evidence_id)
        )
        if following in seen:
            chain.stop = "redirect_loop"
            chain.reason = "The redirects loop back to an earlier address."
            return chain
        seen.add(following)
        chain.head_id = following


def is_current(item: Evidence, now: datetime, policy: Policy) -> bool:
    age = now - item.observed_at
    return timedelta(0) <= age <= timedelta(hours=policy.limits.external_evidence_max_age_hours)


def features_by_target(evidence: list[Evidence]) -> dict[str, tuple[Evidence, UrlFeatures]]:
    return {e.target_id: (e, e.value) for e in evidence if isinstance(e.value, UrlFeatures)}


def current_reputation(evidence: list[Evidence], now: datetime, policy: Policy) -> list[Evidence]:
    """Latest usable result per target and source."""
    latest: dict[tuple[str, str], Evidence] = {}
    for item in evidence:
        if (
            isinstance(item.value, ReputationResult)
            and item.status == CheckStatus.COMPLETED
            and is_current(item, now, policy)
        ):
            key = (item.target_id, item.source)
            if key not in latest or item.observed_at >= latest[key].observed_at:
                latest[key] = item
    return list(latest.values())


def is_detection(item: Evidence) -> bool:
    return isinstance(item.value, ReputationResult) and item.value.result == "detection"


def corroborated(detections: list[Evidence]) -> bool:
    """Two sources with known, different data origins, for one exact URL."""
    exact = [e for e in detections if e.scope == TargetScope.URL and e.independence_group]
    return any(
        a.target_id == b.target_id
        and a.source != b.source
        and a.independence_group != b.independence_group
        for i, a in enumerate(exact)
        for b in exact[i + 1 :]
    )


@dataclass(frozen=True)
class Detections:
    corroborated: dict[str, list[Evidence]]
    unresolved: dict[str, list[Evidence]]
    historical: list[Evidence]


def classify_detections(evidence: list[Evidence], now: datetime, policy: Policy) -> Detections:
    by_target: dict[str, list[Evidence]] = {}
    for item in filter(is_detection, current_reputation(evidence, now, policy)):
        by_target.setdefault(item.target_id, []).append(item)
    return Detections(
        corroborated={t: d for t, d in by_target.items() if corroborated(d)},
        unresolved={t: d for t, d in by_target.items() if not corroborated(d)},
        historical=[e for e in evidence if is_detection(e) and not is_current(e, now, policy)],
    )
