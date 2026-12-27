"""When was the domain registered? Asked of the registry that runs its ending (FRD EV-02).

The list of registries is IANA's, pinned in data/rdap-dns.json. Referrals and redirects are not
followed, because they would reveal the domain to someone the user was not told about.
"""

import hashlib
import json
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

from app.contracts.actions import CheckStatus, CheckType, DataScope
from app.contracts.evidence import RegistrationResult
from app.contracts.inputs import Target
from app.security.transport import SafeClient
from app.tools.base import CheckTool, Observation, ProviderInfo, Quota, ToolContext
from app.tools.provider_api import ProviderFailed, fetch_json, plain_text

BOOTSTRAP = Path(__file__).parent / "data" / "rdap-dns.json"
BOOTSTRAP_SHA256 = "18cbb40fc575062599a4be8e1fdecd84717cf512cab3b31dfdc785023020926c"
# Registries publish no allowance, and an unknown one is not unlimited. This is our own limit.
REGISTRY_QUOTA = Quota(per_minute=10, per_day=500)


class RegistryLookup(CheckTool):
    check = CheckType.REGISTRATION

    def __init__(self, client: SafeClient, host: str, endings: dict[str, str]) -> None:
        self._client = client
        self._endings = endings  # "com" -> base address
        self.provider = ProviderInfo(
            provider_id=host,
            name=f"Domain registry ({host})",
            data_scope=DataScope.REGISTRABLE_DOMAIN,
            fields=("registrable domain", "server network address", "time of request"),
            purpose="Find out when the domain was registered",
            retention_notice="The registry decides what it records and for how long.",
            quota=REGISTRY_QUOTA,
        )

    def covers(self, target: Target) -> bool:
        return self._base(target.registrable_domain) is not None

    def _base(self, domain: str | None) -> str | None:
        return self._endings.get((domain or "").rpartition(".")[2])

    def run(self, target: Target, context: ToolContext) -> list[Observation]:
        def unknown(reason: str) -> list[Observation]:
            return [
                Observation(
                    CheckStatus.UNAVAILABLE,
                    f"{reason} The domain's age is unknown.",
                    context.now(),
                    reason_code="date_unavailable",
                )
            ]

        try:
            status, body = fetch_json(
                self._client,
                f"{self._base(target.value)}domain/{target.value}",
                context,
                headers={"Accept": "application/rdap+json"},
            )
        except ProviderFailed as failure:
            return [failure.observation]
        now = context.now()
        if status == 404:
            return unknown("The registry has no record of this domain.")
        if str(body.get("ldhName", "")).rstrip(".").lower() != target.value:
            return unknown("The registry answered about a different name.")
        dates = _events(body, "registration")
        if not dates:
            return unknown("The registry gives no registration date.")
        if len(dates) > 1 or None in dates:
            return unknown("The registry's dates are unclear or contradict each other.")
        registered = dates.pop()
        if registered is None or registered > now:
            return unknown("The registration date lies in the future.")
        updated = [d for d in _events(body, "last update of rdap database") if d and d <= now]
        value = RegistrationResult(registered_at=registered, registrar=_registrar(body))
        reason = "A registration date was found."
        return [Observation(CheckStatus.COMPLETED, reason, min(updated, default=now), value)]


def _events(body: dict, action: str) -> set[datetime | None]:
    """Dates of one kind of event. None stands for a date without a usable time zone."""
    events = body.get("events")
    return {
        _date(event.get("eventDate"))
        for event in (events if isinstance(events, list) else [])
        if isinstance(event, dict) and str(event.get("eventAction", "")).lower() == action
    }


def _date(value: object) -> datetime | None:
    try:
        moment = datetime.fromisoformat(str(value))
        return moment.astimezone(UTC) if moment.tzinfo else None
    except (ValueError, OverflowError):
        return None


def _registrar(body: dict) -> str | None:
    entities = body.get("entities")
    for entity in entities if isinstance(entities, list) else []:
        if not isinstance(entity, dict) or "registrar" not in (entity.get("roles") or []):
            continue
        card = entity.get("vcardArray")
        lines = card[1] if isinstance(card, list) and len(card) == 2 else []
        for line in lines if isinstance(lines, list) else []:
            if isinstance(line, list) and len(line) == 4 and line[0] == "fn":
                return plain_text(line[3])
    return None


def registry_lookups(client: SafeClient) -> Iterator[RegistryLookup]:
    """One tool per registry server, so each recipient is named and approved separately."""
    data = BOOTSTRAP.read_bytes()
    if hashlib.sha256(data).hexdigest() != BOOTSTRAP_SHA256:
        raise ValueError("the registry list does not match its pinned checksum")
    servers: dict[str, dict[str, str]] = {}
    for endings, addresses in json.loads(data)["services"]:
        secure = next((a for a in addresses if a.startswith("https://")), None)
        if secure:
            base = secure if secure.endswith("/") else f"{secure}/"
            host = urlsplit(base).hostname or ""
            servers.setdefault(host, {}).update(dict.fromkeys(endings, base))
    for host, endings in sorted(servers.items()):
        yield RegistryLookup(client, host, endings)
