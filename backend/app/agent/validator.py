"""Every proposal passes here, whether our own planner or a model made it."""

from dataclasses import dataclass

from app.agent.catalogue import CATALOGUE
from app.contracts.actions import CheckStatus, CheckType, Decision
from app.contracts.evidence import Evidence, HttpResponse
from app.contracts.inputs import Target
from app.contracts.records import InvestigationRecord
from app.services.consent import disclosure_for, permission
from app.tools.base import ToolRegistry


@dataclass(frozen=True)
class Skip:
    """Record the check as not run, with the reason, instead of running it."""

    status: CheckStatus
    code: str
    reason: str


@dataclass(frozen=True)
class Proposal:
    check: CheckType
    target_id: str
    provider_id: str | None
    trigger_evidence_ids: tuple[str, ...]
    purpose: str
    skip: Skip | None = None
    corroborates: bool = False


class ProposalRejected(ValueError):
    """Refused before anything ran. The code is safe to store and to send back to a model."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def validate(proposal: Proposal, record: InvestigationRecord, registry: ToolRegistry) -> None:
    definition = CATALOGUE.get(proposal.check)
    if definition is None:
        raise ProposalRejected("unknown_check")
    target = next((t for t in record.targets if t.target_id == proposal.target_id), None)
    if target is None:
        raise ProposalRejected("unknown_target")
    if target.scope != definition.target_scope:
        raise ProposalRejected("unsuitable_target")
    if not proposal.purpose.strip():
        raise ProposalRejected("no_purpose")
    evidence = {e.evidence_id: e for e in record.evidence}
    if not set(proposal.trigger_evidence_ids) <= set(evidence):
        raise ProposalRejected("unknown_evidence")
    if not all(_supports(evidence[i], target, record) for i in proposal.trigger_evidence_ids):
        raise ProposalRejected("unrelated_evidence")
    if proposal.check != CheckType.LOCAL_INSPECTION and not proposal.trigger_evidence_ids:
        raise ProposalRejected("no_evidence")
    if any(
        (a.check, a.target_id, a.provider_id)
        == (proposal.check, proposal.target_id, proposal.provider_id)
        for a in record.actions
    ):
        raise ProposalRejected("already_ran")
    needs_tool = definition.external and proposal.skip is None
    if needs_tool and (
        proposal.provider_id is None or registry.get(proposal.check, proposal.provider_id) is None
    ):
        raise ProposalRejected("unknown_provider")


def decision_for(
    proposal: Proposal, record: InvestigationRecord, registry: ToolRegistry
) -> Decision | None:
    """The user's answer for this check. None means they have not been asked yet."""
    tool = registry.get(proposal.check, proposal.provider_id)
    if proposal.skip or tool is None:
        return Decision.ALLOW  # nothing leaves the system
    site = record.target(proposal.target_id).site
    return permission(record.consents, disclosure_for(tool, site))


def _supports(item: Evidence, target: Target, record: InvestigationRecord) -> bool:
    """Evidence about the same site, or the redirect that leads there."""
    next_id = item.value.location_target_id if isinstance(item.value, HttpResponse) else None
    return target.site in {record.target(i).site for i in (item.target_id, next_id) if i}
