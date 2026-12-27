"""Google Web Risk: is this address on one of Google's threat lists?

An empty answer is Google's documented "on no list", so it counts as no known match. The answer has
no date. The lists are asked directly, so the time of the answer is the time of observation
(proposal, docs/decisions/0010).
"""

from datetime import datetime
from urllib.parse import quote

from app.contracts.actions import CheckStatus, CheckType, DataScope
from app.contracts.evidence import ReputationResult
from app.contracts.inputs import Target
from app.security.transport import SafeClient
from app.tools.base import CheckTool, Observation, ProviderInfo, Quota, ToolContext
from app.tools.provider_api import ProviderFailed, fetch_json
from app.tools.reputation.base import PURPOSE, no_match, no_result
from app.tools.urls import UrlRejected

SERVICE = "https://webrisk.googleapis.com/v1/uris:search"
# The lists we ask for, and what a match is called in the report. The most telling one comes first.
CATEGORIES = {
    "SOCIAL_ENGINEERING": "phishing",
    "MALWARE": "malware",
    "UNWANTED_SOFTWARE": "unwanted software",
}
LISTS = "&".join(f"threatTypes={name}" for name in CATEGORIES)


class WebRisk(CheckTool):
    check = CheckType.REPUTATION

    def __init__(
        self, client: SafeClient, api_key: str, retention_notice: str, quota: Quota
    ) -> None:
        self._client = client
        self._headers = {"x-goog-api-key": api_key, "Accept": "application/json"}
        self.provider = ProviderInfo(
            provider_id="google-web-risk",
            name="Google Web Risk",
            data_scope=DataScope.EXACT_URL,
            fields=(
                "full address without the part after #",
                "server network address",
                "time of request",
            ),
            purpose=PURPOSE,
            retention_notice=retention_notice,
            # VirusTotal includes Google's lists. The two may be repeating one finding, so they
            # share a group and can never confirm each other (FRD section 8, corroboration).
            independence_group="virustotal",
            quota=quota,
        )

    def run(self, target: Target, context: ToolContext) -> list[Observation]:
        url = f"{SERVICE}?{LISTS}&uri={quote(target.value, safe='')}"
        try:
            status, body = fetch_json(self._client, url, context, headers=self._headers)
        except ProviderFailed as failure:
            return [failure.observation]
        except UrlRejected:  # encoding can make a very long address longer than a request may be
            return [
                no_result(
                    context.now(), "address_too_long", "The address is too long for this source."
                )
            ]
        if status != 200:
            return [_unusable(context.now())]
        return [_interpret(body, context.now())]


def _unusable(now: datetime) -> Observation:
    return no_result(now, "provider_response", "The source gave an unusable answer.")


def _interpret(body: dict, now: datetime) -> Observation:
    if body in ({}, {"threat": {}}):
        return no_match(now)
    threat = body.get("threat")
    found = threat.get("threatTypes") if isinstance(threat, dict) else None
    if (
        not isinstance(found, list)
        or not found
        or any(f not in CATEGORIES for f in map(str, found))
    ):
        return _unusable(now)
    return Observation(
        CheckStatus.COMPLETED,
        # Google also matches the site or folder of an address and does not say which it was.
        "The source lists this address, or the site or folder it belongs to, as harmful.",
        now,
        ReputationResult(
            result="detection",
            category=next(name for key, name in CATEGORIES.items() if key in found),
        ),
    )
