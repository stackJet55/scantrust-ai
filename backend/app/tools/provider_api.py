"""Ask one provider for one JSON document, and turn every failure into an observation."""

import json
import unicodedata
from collections.abc import Callable
from datetime import datetime, timedelta

from app.contracts.actions import CheckStatus
from app.security.transport import OutboundError, SafeClient
from app.tools.base import Observation, ToolContext
from app.tools.urls import parse_url


class ProviderFailed(Exception):
    def __init__(self, observation: Observation) -> None:
        super().__init__(observation.reason_code)
        self.observation = observation


def _next_minute(now: datetime, body: object) -> datetime:
    return now + timedelta(minutes=1)


def fetch_json(
    client: SafeClient,
    url: str,
    context: ToolContext,
    *,
    headers: dict[str, str],
    blocked_until: Callable[[datetime, object], datetime] = _next_minute,
) -> tuple[int, dict]:
    """Return a 200 or 404 answer. Everything else raises ProviderFailed.

    `url` is always built on the provider's fixed address, and redirects are not followed, so a
    credential in `headers` can only reach that provider.
    """

    def failed(
        status: CheckStatus, code: str, reason: str, *, transient=False, until=None
    ) -> ProviderFailed:
        return ProviderFailed(
            Observation(
                status,
                reason,
                context.now(),
                reason_code=code,
                transient=transient,
                blocked_until=until,
            )
        )

    try:
        reply = client.get(
            parse_url(url), timeout=context.timeout_seconds, read_body=True, headers=headers
        )
    except OutboundError as error:
        timed_out = error.status == CheckStatus.TIMED_OUT
        raise failed(
            CheckStatus.TIMED_OUT if timed_out else CheckStatus.UNAVAILABLE,
            "provider_unavailable",
            "The source did not answer in time." if timed_out else "The source is not reachable.",
            transient=error.transient,
        ) from None
    status = reply.status_code
    try:
        body = json.loads(reply.body)
    except (ValueError, RecursionError):
        body = None
    if status == 429:
        until = blocked_until(context.now(), body)
        raise failed(
            CheckStatus.PROBE_REFUSED,
            "provider_rate_limited",
            "The source accepts no more requests for now.",
            until=until,
        )
    if status in (401, 403):
        raise failed(
            CheckStatus.PROBE_REFUSED, "provider_refused", "The source refused the lookup."
        )
    if status >= 500:
        raise failed(
            CheckStatus.UNAVAILABLE,
            "provider_unavailable",
            "The source reported a problem of its own.",
            transient=True,
        )
    if status not in (200, 404) or (status == 200 and not isinstance(body, dict)):
        raise failed(
            CheckStatus.UNAVAILABLE, "provider_response", "The source gave an unusable answer."
        )
    return status, body if isinstance(body, dict) else {}


def plain_text(value: object, limit: int = 100) -> str | None:
    """Provider text for display. Control and direction-changing characters are dropped."""
    if not isinstance(value, str):
        return None
    kept = "".join(c for c in value if not unicodedata.category(c).startswith("C"))
    return kept.strip()[:limit] or None
