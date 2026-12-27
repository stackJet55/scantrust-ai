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
    """A provider gave no usable answer. Carries the observation to record."""

    def __init__(
        self,
        status: CheckStatus,
        code: str,
        reason: str,
        now: datetime,
        *,
        transient: bool = False,
        until: datetime | None = None,
    ) -> None:
        super().__init__(code)
        self.observation = Observation(
            status, reason, now, reason_code=code, transient=transient, blocked_until=until
        )


def unreachable(error: OutboundError, now: datetime) -> ProviderFailed:
    timed_out = error.status == CheckStatus.TIMED_OUT
    return ProviderFailed(
        CheckStatus.TIMED_OUT if timed_out else CheckStatus.UNAVAILABLE,
        "provider_unavailable",
        "The source did not answer in time." if timed_out else "The source is not reachable.",
        now,
        transient=error.transient,
    )


def refused(now: datetime) -> ProviderFailed:
    return ProviderFailed(
        CheckStatus.PROBE_REFUSED, "provider_refused", "The source refused the request.", now
    )


def unusable(now: datetime) -> ProviderFailed:
    return ProviderFailed(
        CheckStatus.UNAVAILABLE, "provider_response", "The source gave an unusable answer.", now
    )


def raise_for_status(status: int, now: datetime, until: datetime) -> None:
    """What an HTTP error from a provider means. After a 429 nobody asks again before `until`."""
    if status == 429:
        raise ProviderFailed(
            CheckStatus.PROBE_REFUSED,
            "provider_rate_limited",
            "The source accepts no more requests for now.",
            now,
            until=until,
        )
    if status in (401, 403):
        raise refused(now)
    if status >= 500:
        raise ProviderFailed(
            CheckStatus.UNAVAILABLE,
            "provider_unavailable",
            "The source reported a problem of its own.",
            now,
            transient=True,
        )


def next_minute(now: datetime, body: object) -> datetime:
    return now + timedelta(minutes=1)


def fetch_json(
    client: SafeClient,
    url: str,
    context: ToolContext,
    *,
    headers: dict[str, str],
    blocked_until: Callable[[datetime, object], datetime] = next_minute,
) -> tuple[int, dict]:
    """Return a 200 or 404 answer. Everything else raises ProviderFailed.

    `url` is always built on the provider's fixed address, and redirects are not followed, so a
    credential in `headers` can only reach that provider.
    """
    try:
        reply = client.get(
            parse_url(url), timeout=context.timeout_seconds, read_body=True, headers=headers
        )
    except OutboundError as error:
        raise unreachable(error, context.now()) from None
    now, status = context.now(), reply.status_code
    try:
        body = json.loads(reply.body)
    except (ValueError, RecursionError):
        body = None
    raise_for_status(status, now, blocked_until(now, body))
    if status not in (200, 404) or (status == 200 and not isinstance(body, dict)):
        raise unusable(now)
    return status, body if isinstance(body, dict) else {}


def plain_text(value: object, limit: int = 100) -> str | None:
    """Provider text for display. Control and direction-changing characters are dropped."""
    if not isinstance(value, str):
        return None
    kept = "".join(c for c in value if not unicodedata.category(c).startswith("C"))
    return kept.strip()[:limit] or None
