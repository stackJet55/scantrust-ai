"""Essential checks (FRD BR-04). Coverage never depends on the score."""

from datetime import datetime

from app.contracts.evidence import Evidence, ReputationResult, TargetScope
from app.contracts.reports import Coverage, EssentialCheck
from app.engine.facts import Chain, current_reputation, features_by_target
from app.engine.scoring import chain_start
from app.policy.loader import Policy


def assess_coverage(
    evidence: list[Evidence], chain: Chain, now: datetime, policy: Policy
) -> Coverage:
    local = features_by_target(evidence).get(chain_start(chain))
    lookups = [
        e
        for e in current_reputation(evidence, now, policy)
        if e.target_id == chain.final_id and e.scope == TargetScope.URL
    ]
    if chain.final_id is None:
        reputation_reason = "The final address is not confirmed, so it could not be looked up."
    elif lookups:
        reputation_reason = "A current result exists for the exact final address."
    elif any(
        e.target_id == chain.final_id and isinstance(e.value, ReputationResult) for e in evidence
    ):
        hours = policy.limits.external_evidence_max_age_hours
        reputation_reason = (
            f"The only results for the exact final address are older than {hours} hours."
        )
    else:
        reputation_reason = "No source returned a current result for the exact final address."
    checks = [
        EssentialCheck(
            check="local_inspection",
            satisfied=local is not None,
            reason="The address was inspected locally."
            if local
            else "Local inspection did not complete.",
            evidence_ids=[local[0].evidence_id] if local else [],
        ),
        EssentialCheck(
            check="destination_resolution",
            satisfied=chain.final_id is not None,
            reason=chain.reason,
            evidence_ids=chain.evidence_ids,
        ),
        EssentialCheck(
            check="final_url_reputation",
            satisfied=bool(lookups),
            reason=reputation_reason,
            evidence_ids=[e.evidence_id for e in lookups],
        ),
    ]
    complete = all(c.satisfied for c in checks)
    return Coverage(status="Complete" if complete else "Partial", checks=checks)
