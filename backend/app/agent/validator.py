"""Every proposal passes here, whoever made it. Phase 3 model proposals use the same gate."""

from dataclasses import dataclass

from app.agent.catalogue import CATALOGUE
from app.contracts.actions import CheckStatus, CheckType
from app.contracts.records import InvestigationRecord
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
    pass


def validate(proposal: Proposal, record: InvestigationRecord, registry: ToolRegistry) -> None:
    definition = CATALOGUE.get(proposal.check)
    if definition is None:
        raise ProposalRejected("unknown check")
    target = next((t for t in record.targets if t.target_id == proposal.target_id), None)
    if target is None or target.scope != definition.target_scope:
        raise ProposalRejected("unknown or unsuitable target")
    if not proposal.purpose.strip():
        raise ProposalRejected("no purpose given")
    if not set(proposal.trigger_evidence_ids) <= {e.evidence_id for e in record.evidence}:
        raise ProposalRejected("unknown evidence reference")
    if proposal.check != CheckType.LOCAL_INSPECTION and not proposal.trigger_evidence_ids:
        raise ProposalRejected("a follow-up check must cite evidence")
    if any(
        (a.check, a.target_id, a.provider_id)
        == (proposal.check, proposal.target_id, proposal.provider_id)
        for a in record.actions
    ):
        raise ProposalRejected("equivalent check already ran")
    needs_tool = definition.external and proposal.skip is None
    if needs_tool and (
        proposal.provider_id is None or registry.get(proposal.check, proposal.provider_id) is None
    ):
        raise ProposalRejected("unknown provider")
