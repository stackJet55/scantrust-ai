"""Rule-driven planner: which checks are still worth running, most important first."""

from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime

from app.agent.validator import Proposal, Skip
from app.contracts.actions import CheckStatus, CheckType
from app.contracts.evidence import Evidence, TargetScope
from app.contracts.inputs import Target
from app.contracts.records import InvestigationRecord
from app.engine.facts import (
    Chain,
    build_chain,
    corroborated,
    current_reputation,
    features_by_target,
    is_detection,
)
from app.security.destination import is_public_address
from app.tools.base import CheckTool, ToolRegistry

_NOT_CONFIGURED = Skip(
    CheckStatus.UNAVAILABLE, "not_configured", "No provider is configured for this check."
)
_NOT_COVERED = Skip(
    CheckStatus.UNAVAILABLE,
    "not_covered",
    "No configured provider can answer this for the address.",
)
_NOT_PUBLIC = Skip(
    CheckStatus.POLICY_BLOCKED,
    "non_public_address",
    "The address is not on the public internet, so it was not sent to a reputation source.",
)
# Names that only mean something inside one computer or network (RFC 6761, 6762, 8375 and ICANN).
_LOCAL_NAMES = ("localhost", "local", "internal", "home.arpa")


@dataclass
class Plan:
    """Essential checks (FRD BR-04) run whatever a model says. Follow-ups may be reordered."""

    essential: list[Proposal] = field(default_factory=list)
    follow_ups: list[Proposal] = field(default_factory=list)


def propose(record: InvestigationRecord, registry: ToolRegistry, now: datetime) -> list[Proposal]:
    """Everything worth running that has not run yet, in the fixed order."""
    current = plan(record, registry, now)
    return current.essential + current.follow_ups


def plan(record: InvestigationRecord, registry: ToolRegistry, now: datetime) -> Plan:
    """Called again after every result, so each new fact can redirect the investigation.

    Order: local inspection, destination, reputation of the final address, independent
    corroboration, then domain age and the addresses passed on the way.
    """
    chain = build_chain(record.evidence, record.selected_target_id, record.policy)
    inspected = features_by_target(record.evidence)
    urls = _observed_urls(record, chain)
    done = {(a.check, a.target_id, a.provider_id) for a in record.actions}

    essential: list[Proposal] = [
        Proposal(
            CheckType.LOCAL_INSPECTION,
            url.target_id,
            None,
            _discovered_by(chain, url),
            "Inspect the address before any outside contact",
        )
        for url in urls
    ]
    # Follow-ups cite the inspection that raised them. An address that could not be
    # inspected raises none.
    ready = [u for u in urls if u.target_id in inspected]
    if chain.stop is None and chain.head_id in inspected:
        essential += _destination(record, registry, chain, inspected[chain.head_id][0])
    lookups = list(_reputation(record, registry, ready, chain, inspected, now))
    confirmations = [p for p in lookups if p.corroborates]
    first_lookups = [p for p in lookups if not p.corroborates]
    essential += [p for p in first_lookups if p.target_id == chain.final_id]
    # The final address comes first among the confirmations too.
    follow_ups = sorted(confirmations, key=lambda p: p.target_id != chain.final_id)
    follow_ups += _registration(record, registry, ready, inspected)
    follow_ups += [p for p in first_lookups if p.target_id != chain.final_id]

    def new(proposals: list[Proposal]) -> list[Proposal]:
        return [p for p in proposals if (p.check, p.target_id, p.provider_id) not in done]

    return Plan(new(essential), new(follow_ups))


def _observed_urls(record: InvestigationRecord, chain: Chain) -> list[Target]:
    ids = [record.selected_target_id, *(t.destination_id for t in chain.transitions)]
    return [record.target(i) for i in dict.fromkeys(ids)]


def _discovered_by(chain: Chain, url: Target) -> tuple[str, ...]:
    return tuple(t.evidence_id for t in chain.transitions if t.destination_id == url.target_id)[:1]


def _first(registry: ToolRegistry, check: CheckType, target: Target) -> CheckTool | None:
    return next((t for t in registry.for_check(check) if t.covers(target)), None)


def _related(record: InvestigationRecord, scope: TargetScope, value: str | None) -> Target | None:
    return next((t for t in record.targets if t.scope == scope and t.value == value), None)


def _simple(
    registry: ToolRegistry, check: CheckType, target: Target, trigger: Evidence, purpose: str
) -> Proposal:
    tool = _first(registry, check, target)
    missing = _NOT_COVERED if registry.for_check(check) else _NOT_CONFIGURED
    return Proposal(
        check,
        target.target_id,
        tool.provider.provider_id if tool else None,
        (trigger.evidence_id,),
        purpose,
        None if tool else missing,
    )


def _destination(
    record: InvestigationRecord, registry: ToolRegistry, chain: Chain, trigger: Evidence
) -> Iterator[Proposal]:
    """Resolve the current end of the trail, then make one request to it."""
    head = record.target(chain.head_id)
    host = _related(record, TargetScope.HOST, head.host)
    purpose = "Confirm where the link ends"
    if head.host in record.policy.lists.shortening_hosts:
        purpose = "Find the destination hidden by a link shortener (R-07)"
    contact = _simple(registry, CheckType.DESTINATION, head, trigger, purpose)
    if head.is_ip or host is None:
        yield contact
        return
    lookup = next(
        (
            e
            for e in reversed(record.evidence)
            if e.check == CheckType.DNS and e.target_id == host.target_id
        ),
        None,
    )
    if lookup is None:
        yield _simple(
            registry, CheckType.DNS, host, trigger, "Check that the host exists and is public"
        )
    elif lookup.value is not None:
        yield contact
    else:
        reason = f"The site was not contacted. {lookup.reason}"
        if lookup.status == CheckStatus.DECLINED:  # the user may well have allowed the site itself
            reason = (
                "The site was not contacted, because you declined the DNS check it needs first."
            )
        yield Proposal(
            contact.check,
            contact.target_id,
            contact.provider_id,
            (lookup.evidence_id,),
            purpose,
            Skip(
                lookup.status,
                lookup.reason_code or lookup.status.value,
                reason,
            ),
        )


def _registration(
    record: InvestigationRecord,
    registry: ToolRegistry,
    urls: list[Target],
    inspected: dict[str, tuple[Evidence, object]],
) -> Iterator[Proposal]:
    seen = set()
    for url in urls:
        domain = _related(record, TargetScope.DOMAIN, url.registrable_domain)
        if domain and domain.target_id not in seen:
            seen.add(domain.target_id)
            yield _simple(
                registry,
                CheckType.REGISTRATION,
                domain,
                inspected[url.target_id][0],
                "Find the age of the domain (R-08, R-09)",
            )


def _is_public(record: InvestigationRecord, url: Target) -> bool:
    """False for an address of a private network. It would tell a source about that network."""
    if url.is_ip:
        return is_public_address(url.host.strip("[]"))
    name = url.host.rstrip(".")
    if "." not in name or any(name.endswith(f".{local}") for local in _LOCAL_NAMES):
        return False
    host = _related(record, TargetScope.HOST, url.host)
    return not any(
        e.status == CheckStatus.POLICY_BLOCKED and e.reason_code == "non_public_address"
        for e in record.evidence
        if e.target_id == url.target_id or (host and e.target_id == host.target_id)
    )


def _reputation(
    record: InvestigationRecord,
    registry: ToolRegistry,
    urls: list[Target],
    chain: Chain,
    inspected: dict[str, tuple[Evidence, object]],
    now: datetime,
) -> Iterator[Proposal]:
    """Look up the selected address, the first address on each new site, and the final one."""
    tools = registry.for_check(CheckType.REPUTATION)
    usable = current_reputation(record.evidence, now, record.policy)
    sites = set()
    for url in urls:
        if url.site in sites and url.target_id != chain.final_id:
            continue
        sites.add(url.site)
        inspection = inspected[url.target_id][0].evidence_id
        if not tools:
            yield Proposal(
                CheckType.REPUTATION, url.target_id, None, (inspection,),
                "Check for existing reports about this address", _NOT_CONFIGURED,
            )  # fmt: skip
            continue
        if not _is_public(record, url):
            yield Proposal(
                CheckType.REPUTATION, url.target_id, None, (inspection,),
                "Check for existing reports about this address", _NOT_PUBLIC,
            )  # fmt: skip
            continue
        results = [e for e in usable if e.target_id == url.target_id]
        detections = [e for e in results if is_detection(e)]
        tried = {
            e.source
            for e in record.evidence
            if e.target_id == url.target_id and e.check == CheckType.REPUTATION
        }
        untried = [t for t in tools if t.provider.provider_id not in tried]
        confirming = bool(detections) and not corroborated(detections)
        if confirming:
            groups = {e.independence_group for e in detections} | {None}
            untried = [t for t in untried if t.provider.independence_group not in groups]
            trigger = detections[0].evidence_id
            purpose = "Seek independent confirmation of a detection"
        elif results:
            continue
        else:
            trigger = inspection
            purpose = (
                "Try another source after one without a current result"
                if tried
                else "Check for existing reports about this address"
            )
        for tool in untried[:1]:
            yield Proposal(
                CheckType.REPUTATION,
                url.target_id,
                tool.provider.provider_id,
                (trigger,),
                purpose,
                corroborates=confirming,
            )
