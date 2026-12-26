"""First matching row of FRD BR-03. The model and the planner have no say here."""

from app.contracts.reports import Coverage, Score, Verdict, VerdictDecision
from app.policy.loader import Policy


def decide_verdict(
    *,
    has_corroborated: bool,
    has_unresolved: bool,
    score: Score | None,
    coverage: Coverage,
    policy: Policy,
) -> VerdictDecision:
    if has_corroborated:
        return VerdictDecision(
            verdict=Verdict.HIGH_RISK,
            decision_row=1,
            reason="Two independent sources currently report the same exact address as harmful.",
            guidance="Avoid the link. Reach the organization independently.",
        )
    threshold = policy.thresholds.suspicious_score_from
    if has_unresolved or (score is not None and score.capped >= threshold):
        reason = (
            "A reputation source reports a detection that is not independently confirmed. "
            "That alone is enough for this verdict, whatever the score."
            if has_unresolved
            else f"The score of {score.capped} is at or above {threshold}."
        )
        return VerdictDecision(
            verdict=Verdict.SUSPICIOUS,
            decision_row=2,
            reason=reason,
            guidance="Verify the destination through a trusted channel before proceeding.",
        )
    if score is None or coverage.status != "Complete":
        gaps = " ".join(c.reason for c in coverage.checks if not c.satisfied)
        return VerdictDecision(
            verdict=Verdict.INCONCLUSIVE,
            decision_row=3,
            reason=f"Essential information is missing. {gaps}".strip(),
            guidance=(
                "Not enough is known to judge this link. Check it with the organization "
                "directly, or try the scan again."
            ),
        )
    return VerdictDecision(
        verdict=Verdict.NO_STRONG_WARNING,
        decision_row=4,
        reason=f"All essential checks finished and the score of {score.capped} is below "
        f"{threshold}.",
        guidance="Completed checks found no strong warning. Safety remains unverified.",
    )
