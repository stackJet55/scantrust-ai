"""Existing VirusTotal reports about an exact address. Nothing is submitted or re-analysed.

How counts become a result is a proposal waiting for approval (docs/decisions/0004):
a detection needs one engine calling the address malicious, and a no-match needs at least one
calling it harmless with none calling it malicious or suspicious.
"""

from base64 import urlsafe_b64encode
from collections import Counter
from datetime import UTC, datetime, timedelta

from app.contracts.actions import CheckType, DataScope
from app.contracts.inputs import Target
from app.security.transport import SafeClient
from app.services.quotas import day_of
from app.tools.base import CheckTool, Observation, ProviderInfo, Quota, ToolContext
from app.tools.provider_api import ProviderFailed, fetch_json
from app.tools.reputation.base import PURPOSE, detection, no_match, no_result
from app.tools.urls import UrlRejected, parse_url

SERVICE = "https://www.virustotal.com/api/v3/urls/"
CATEGORIES = {"phishing", "malware", "malicious"}


class VirusTotal(CheckTool):
    check = CheckType.REPUTATION

    def __init__(self, client: SafeClient, api_key: str, retention_notice: str) -> None:
        self._client = client
        self._headers = {"x-apikey": api_key, "Accept": "application/json"}
        self.provider = ProviderInfo(
            provider_id="virustotal",
            name="VirusTotal",
            data_scope=DataScope.EXACT_URL,
            fields=(
                "full address without the part after #",
                "server network address",
                "time of request",
            ),
            purpose=PURPOSE,
            retention_notice=retention_notice,
            # Its engines share one collection, so together they count as one source.
            independence_group="virustotal",
            quota=Quota(per_minute=4, per_day=500),
        )

    def run(self, target: Target, context: ToolContext) -> list[Observation]:
        identifier = urlsafe_b64encode(target.value.encode()).decode().rstrip("=")
        try:
            status, body = fetch_json(
                self._client,
                SERVICE + identifier,
                context,
                headers=self._headers,
                blocked_until=_blocked_until,
            )
        except ProviderFailed as failure:
            return [failure.observation]
        except UrlRejected:  # encoding can make a very long address longer than a request may be
            return [
                no_result(
                    context.now(), "address_too_long", "The address is too long for this source."
                )
            ]
        if status == 404:
            return [
                no_result(
                    context.now(),
                    "no_report",
                    "The source has no report about this address. That is not a clean result.",
                )
            ]
        return [_interpret(body, target, context.now())]


def _interpret(body: dict, target: Target, now: datetime) -> Observation:
    data = body.get("data")
    attributes = data.get("attributes") if isinstance(data, dict) else None
    if not isinstance(attributes, dict):
        return no_result(now, "provider_response", "The source gave an unusable answer.")
    try:
        same = parse_url(str(attributes.get("url", ""))).comparison == target.value
    except UrlRejected:
        same = False
    if not same:
        return no_result(
            now, "different_target", "The source's report is about a different address."
        )
    analysed = attributes.get("last_analysis_date")
    if type(analysed) is not int or not 0 < analysed <= now.timestamp():
        return no_result(now, "date_unavailable", "The source's report has no usable date.")
    observed = datetime.fromtimestamp(analysed, UTC)
    stats = attributes.get("last_analysis_stats")
    counts = [
        stats.get(name) if isinstance(stats, dict) else None
        for name in ("malicious", "suspicious", "harmless")
    ]
    if any(type(count) is not int or count < 0 for count in counts):
        return no_result(now, "provider_response", "The source gave an unusable answer.")
    malicious, suspicious, harmless = counts
    if malicious:
        return detection(observed, _category(attributes.get("last_analysis_results")))
    if suspicious:
        return no_result(
            now, "inconclusive", "Some engines call the address suspicious, none malicious."
        )
    if not harmless:
        return no_result(now, "inconclusive", "No engine gave an opinion about the address.")
    return no_match(observed)


def _category(results: object) -> str | None:
    found = Counter(
        r["result"]
        for r in (results.values() if isinstance(results, dict) else ())
        if isinstance(r, dict)
        and r.get("category") == "malicious"
        and str(r.get("result")) in CATEGORIES
    )
    return found.most_common(1)[0][0] if found else None


def _blocked_until(now: datetime, body: object) -> datetime:
    """The daily allowance returns at 00:00 UTC. Any other limit is given a minute."""
    error = body.get("error") if isinstance(body, dict) else None
    if isinstance(error, dict) and error.get("code") == "QuotaExceededError":
        return day_of(now) + timedelta(days=1)
    return now + timedelta(minutes=1)
