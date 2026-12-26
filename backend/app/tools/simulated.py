"""Fixture-backed checks for tests and local demos. Settings refuse these in production.

Every observation is stamped as simulated. A target the scenario does not describe
returns "unavailable", never a clean result.
"""

import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Literal
from urllib.parse import urljoin

from app.contracts.actions import CheckStatus, CheckType, DataScope
from app.contracts.base import Contract
from app.contracts.evidence import (
    CertificateResult,
    DnsResult,
    HttpResponse,
    RegistrationResult,
    ReputationResult,
)
from app.contracts.inputs import Target
from app.security.destination import is_public_address
from app.tools.base import CheckTool, Observation, ProviderInfo, ToolContext, ToolRegistry
from app.tools.urls import UrlRejected

_NOTICE = "Simulated provider for testing. Nothing leaves this system."


class SimulatedResponse(Contract):
    status: int | None = None
    location: str | None = None
    certificate_failure: str | None = None
    failure: Literal["timeout", "network"] | None = None
    security_headers: list[str] = []


class SimulatedRegistration(Contract):
    age_days: int
    registrar: str = "Example Registrar"


class SimulatedLookup(Contract):
    result: Literal["detection", "no_match", "outage", "quota_exhausted", "refused"]
    category: str | None = None
    age_hours: float = 0


class SimulatedProvider(Contract):
    provider_id: str
    name: str
    independence_group: str | None = None
    lookups: dict[str, SimulatedLookup] = {}


class Scenario(Contract):
    description: str
    dns: dict[str, list[str]] = {}
    responses: dict[str, SimulatedResponse] = {}
    registration: dict[str, SimulatedRegistration] = {}
    reputation: list[SimulatedProvider] = []


class _Simulated:
    check: CheckType

    def __init__(self, scenario: Scenario, provider: ProviderInfo) -> None:
        self.scenario = scenario
        self.provider = provider


def _failed(status: CheckStatus, code: str, reason: str, at: datetime, transient=False):
    return [Observation(status, reason, at, reason_code=code, transient=transient)]


class SimulatedDns(_Simulated):
    check = CheckType.DNS

    def run(self, target: Target, context: ToolContext) -> list[Observation]:
        now, addresses = context.now(), self.scenario.dns.get(target.host)
        if not addresses:
            return _failed(
                CheckStatus.UNAVAILABLE, "nxdomain", "The host name does not resolve.", now
            )
        if not all(is_public_address(a) for a in addresses):
            return _failed(
                CheckStatus.POLICY_BLOCKED,
                "non_public_address",
                "The host resolves to a non-public address, so it was not contacted.",
                now,
            )
        value = DnsResult(addresses=addresses)
        return [Observation(CheckStatus.COMPLETED, "The host name resolves.", now, value)]


class SimulatedDestination(_Simulated):
    check = CheckType.DESTINATION

    def run(self, target: Target, context: ToolContext) -> list[Observation]:
        now = context.now()
        if target.is_ip and not is_public_address(target.host):
            return _failed(
                CheckStatus.POLICY_BLOCKED,
                "non_public_address",
                "The destination is a non-public address, so it was not contacted.",
                now,
            )
        response = self.scenario.responses.get(target.value)
        if response is None:
            return _failed(
                CheckStatus.UNAVAILABLE, "network_failure", "No connection could be made.", now
            )
        if response.failure == "timeout":
            return _failed(CheckStatus.TIMED_OUT, "timeout", "The site did not answer.", now, True)
        if response.failure or response.status is None and not response.certificate_failure:
            return _failed(
                CheckStatus.UNAVAILABLE, "network_failure", "The connection failed.", now, True
            )
        observations = []
        if target.value.startswith("https:"):
            failure = response.certificate_failure
            observations.append(
                Observation(
                    CheckStatus.COMPLETED,
                    f"Certificate validation failed: {failure}."
                    if failure
                    else "The certificate is valid. This does not show who runs the site.",
                    now,
                    CertificateResult(valid=not failure, failure=failure),
                )
            )
            if failure:
                return observations + _failed(
                    CheckStatus.UNAVAILABLE,
                    "invalid_certificate",
                    "The connection stopped because the certificate is not valid.",
                    now,
                )
        return [*observations, self._response(target, response, context)]

    @staticmethod
    def _response(target: Target, response: SimulatedResponse, context: ToolContext) -> Observation:
        status = response.status or 0
        location_id, code, reason = None, None, f"The site answered with HTTP {status}."
        if 300 <= status < 400:
            try:
                if not response.location:
                    raise UrlRejected("missing_location", "")
                location_id = context.register_url(urljoin(target.raw, response.location)).target_id
                reason = f"HTTP {status} redirects to another address."
            except UrlRejected:
                code = "unusable_location"
                reason = f"HTTP {status} redirects without a usable web address."
        value = HttpResponse(
            status_code=status,
            is_redirect=300 <= status < 400,
            location_target_id=location_id,
            security_headers=response.security_headers,
        )
        refused = status in {401, 403, 429}
        return Observation(
            CheckStatus.PROBE_REFUSED if refused else CheckStatus.COMPLETED,
            reason,
            context.now(),
            value,
            reason_code=code,
            transient=status >= 500,
        )


class SimulatedRegistrationLookup(_Simulated):
    check = CheckType.REGISTRATION

    def run(self, target: Target, context: ToolContext) -> list[Observation]:
        now, record = context.now(), self.scenario.registration.get(target.value)
        if record is None:
            return _failed(
                CheckStatus.UNAVAILABLE,
                "date_unavailable",
                "The registration date is not available. The domain's age is unknown.",
                now,
            )
        value = RegistrationResult(
            registered_at=now - timedelta(days=record.age_days), registrar=record.registrar
        )
        return [Observation(CheckStatus.COMPLETED, "A registration date was found.", now, value)]


class SimulatedReputation(_Simulated):
    check = CheckType.REPUTATION

    def __init__(
        self, scenario: Scenario, provider: ProviderInfo, lookups: dict[str, SimulatedLookup]
    ) -> None:
        super().__init__(scenario, provider)
        self.lookups = lookups

    def run(self, target: Target, context: ToolContext) -> list[Observation]:
        now, lookup = context.now(), self.lookups.get(target.value)
        if lookup is None or lookup.result == "outage":
            return _failed(
                CheckStatus.UNAVAILABLE, "no_data", "The source returned no result.", now
            )
        if lookup.result == "quota_exhausted":
            return _failed(
                CheckStatus.QUOTA_EXHAUSTED, "quota", "The source's quota is used up.", now
            )
        if lookup.result == "refused":
            return _failed(
                CheckStatus.PROBE_REFUSED, "refused", "The source refused the lookup.", now
            )
        value = ReputationResult(result=lookup.result, category=lookup.category)
        reason = (
            "The source lists this exact address as harmful."
            if lookup.result == "detection"
            else "The source has no known match for this exact address."
        )
        observed = now - timedelta(hours=lookup.age_hours)
        return [Observation(CheckStatus.COMPLETED, reason, observed, value)]


def _provider(provider_id: str, name: str, scope: DataScope, fields: tuple[str, ...], purpose: str,
              group: str | None = None) -> ProviderInfo:  # fmt: skip
    return ProviderInfo(provider_id, name, scope, fields, purpose, _NOTICE, group, simulated=True)


def build_simulated_registry(scenario_path: Path) -> ToolRegistry:
    scenario = Scenario.model_validate(json.loads(scenario_path.read_text(encoding="utf-8")))
    tools: list[CheckTool] = [
        SimulatedDns(
            scenario,
            _provider("fixture-dns", "Simulated DNS resolver", DataScope.HOSTNAME,
                      ("host name",), "Find out whether the host exists and is public"),
        ),
        SimulatedDestination(
            scenario,
            _provider("destination-site", "The website itself (simulated)", DataScope.EXACT_URL,
                      ("full address", "server network address", "time of request"),
                      "Follow redirects one step at a time to confirm where the link ends"),
        ),
        SimulatedRegistrationLookup(
            scenario,
            _provider("fixture-registration", "Simulated registration lookup",
                      DataScope.REGISTRABLE_DOMAIN, ("registrable domain",),
                      "Find out when the domain was registered"),
        ),
    ]  # fmt: skip
    tools += [
        SimulatedReputation(
            scenario,
            _provider(p.provider_id, p.name, DataScope.EXACT_URL, ("full address",),
                      "Check whether this exact address is already reported as harmful",
                      p.independence_group),
            p.lookups,
        )
        for p in scenario.reputation
    ]  # fmt: skip
    return ToolRegistry(tools)
