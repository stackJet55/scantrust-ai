"""One request to one address (FRD EV-03, EV-04). The planner decides whether to go further."""

from urllib.parse import urljoin

from app.contracts.actions import CheckStatus, CheckType, DataScope
from app.contracts.evidence import HttpResponse
from app.contracts.inputs import Target
from app.security.transport import OutboundError, SafeClient
from app.tools.base import CheckTool, Observation, ProviderInfo, ToolContext
from app.tools.tls import invalid_certificate, stopped_by_certificate, valid_certificate
from app.tools.urls import UrlRejected, parse_url

SECURITY_HEADERS = (
    "strict-transport-security",
    "content-security-policy",
    "x-frame-options",
    "x-content-type-options",
    "referrer-policy",
)


def response_observation(
    target: Target,
    status: int,
    locations: list[str],
    security_headers: list[str],
    context: ToolContext,
) -> Observation:
    """Record one response. A redirect's destination becomes a known target, nothing more."""
    location_id, code, reason = None, None, f"The site answered with HTTP {status}."
    redirect = 300 <= status < 400
    if redirect:
        try:
            if len(locations) != 1 or not locations[0]:
                raise UrlRejected("missing_location", "")
            location_id = context.register_url(urljoin(target.raw, locations[0])).target_id
            reason = f"HTTP {status} redirects to another address."
        except ValueError:  # UrlRejected, or an address urljoin itself cannot read
            code = "unusable_location"
            reason = f"HTTP {status} redirects without a usable web address."
    return Observation(
        CheckStatus.PROBE_REFUSED if status in {401, 403, 429} else CheckStatus.COMPLETED,
        reason,
        context.now(),
        HttpResponse(
            status_code=status,
            is_redirect=redirect,
            location_target_id=location_id,
            security_headers=security_headers,
        ),
        reason_code=code,
        transient=status >= 500,
    )


class DestinationCheck(CheckTool):
    check = CheckType.DESTINATION
    provider = ProviderInfo(
        provider_id="destination-site",
        name="The website itself",
        data_scope=DataScope.EXACT_URL,
        fields=("full address", "server network address", "time of request"),
        purpose="Follow redirects one step at a time to confirm where the link ends",
        retention_notice="The website decides what it records and for how long. Opening a "
        "personal link can tell its sender that the link was used.",
    )

    def __init__(self, client: SafeClient) -> None:
        self._client = client

    def run(self, target: Target, context: ToolContext) -> list[Observation]:
        try:
            reply = self._client.get(parse_url(target.value), timeout=context.timeout_seconds)
        except OutboundError as error:
            now = context.now()
            if error.certificate_failure:
                failed = invalid_certificate(now, error.certificate_failure)
                return [failed, stopped_by_certificate(now)]
            stopped = Observation(
                error.status,
                error.reason,
                now,
                reason_code=error.code,
                transient=error.transient,
            )
            return [valid_certificate(now), stopped] if error.certificate_valid else [stopped]
        headers = [name for name in SECURITY_HEADERS if reply.header(name)]
        answer = response_observation(
            target, reply.status_code, reply.header("location"), headers, context
        )
        if target.value.startswith("https:"):
            return [valid_certificate(context.now(), reply.certificate_expires), answer]
        return [answer]
