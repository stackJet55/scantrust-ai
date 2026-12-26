"""Deny-by-default permissions per provider, kind of data and site (FRD UI-05, PR-05)."""

import hashlib
from collections.abc import Iterable
from datetime import datetime

from app.contracts.actions import (
    CheckType,
    ConsentRecord,
    DataScope,
    Decision,
    DisclosureDecision,
    DisclosureOption,
)
from app.contracts.inputs import Target
from app.tools.base import Recipient, ToolRegistry

DISCLOSURE_VERSION = "D1"
_ESSENTIAL = {CheckType.DNS, CheckType.DESTINATION, CheckType.REPUTATION}


class UnknownDisclosure(ValueError):
    pass


def disclosure_for(recipient: Recipient, site: str) -> DisclosureOption:
    info, check = recipient.provider, recipient.check
    identity = "|".join(
        [DISCLOSURE_VERSION, check, info.provider_id, info.data_scope, site, *info.fields]
    )
    return DisclosureOption(
        disclosure_id="dsc-" + hashlib.sha256(identity.encode()).hexdigest()[:20],
        disclosure_version=DISCLOSURE_VERSION,
        check=check,
        provider_id=info.provider_id,
        provider_name=info.name,
        target_scope=site,
        data_scope=info.data_scope,
        fields=list(info.fields),
        purpose=info.purpose,
        essential=check in _ESSENTIAL,
        retention_notice=info.retention_notice,
        simulated=info.simulated,
    )


def options_for(registry: ToolRegistry, url: Target) -> list[DisclosureOption]:
    """Everything that could be disclosed about one URL's site."""
    recipients: list[Recipient] = [
        tool
        for tool in registry.all()
        if tool.covers(url)
        and not (tool.check == CheckType.DNS and url.is_ip)
        and not (
            tool.provider.data_scope == DataScope.REGISTRABLE_DOMAIN
            and url.registrable_domain is None
        )
    ]
    if registry.planner:
        recipients.append(registry.planner)
    return [disclosure_for(recipient, url.site) for recipient in recipients]


def permission(consents: Iterable[ConsentRecord], option: DisclosureOption) -> Decision | None:
    """None means the user has not been asked about this scope yet.

    A provider the user already declined stays declined on new sites, so one "no" is not
    followed by the same question at every redirect. Approval never carries over.
    """
    carried = None
    for record in reversed(list(consents)):
        if record.disclosure_id == option.disclosure_id:
            return record.decision
        if (
            record.decision == Decision.DENY
            and record.provider_id == option.provider_id
            and record.data_scope == option.data_scope
        ):
            carried = Decision.DENY
    return carried


def record_decisions(
    options: list[DisclosureOption], decisions: list[DisclosureDecision], now: datetime
) -> list[ConsentRecord]:
    """One record per offered option. Anything the user did not answer is a denial."""
    offered = {o.disclosure_id for o in options}
    if any(d.disclosure_id not in offered for d in decisions):
        raise UnknownDisclosure
    answers: dict[str, Decision] = {}
    for item in decisions:
        # A contradictory pair counts as a denial.
        if answers.get(item.disclosure_id) != Decision.DENY:
            answers[item.disclosure_id] = item.decision
    return [
        ConsentRecord(
            disclosure_id=o.disclosure_id,
            disclosure_version=o.disclosure_version,
            provider_id=o.provider_id,
            target_scope=o.target_scope,
            data_scope=o.data_scope,
            fields=o.fields,
            decision=answers.get(o.disclosure_id, Decision.DENY),
            decided_at=now,
        )
        for o in options
    ]
