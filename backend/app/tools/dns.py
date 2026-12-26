"""Does the host exist, and is it public? (FRD EV-02, PR-01)"""

from app.contracts.actions import CheckStatus, CheckType, DataScope
from app.contracts.evidence import DnsResult
from app.contracts.inputs import Target
from app.security.resolver import Resolver
from app.security.transport import OutboundError, lookup
from app.tools.base import CheckTool, Observation, ProviderInfo, ToolContext


class DnsCheck(CheckTool):
    check = CheckType.DNS

    def __init__(self, resolver: Resolver, name: str, retention_notice: str) -> None:
        self._resolver = resolver
        self.provider = ProviderInfo(
            provider_id="dns-resolver",
            name=name,
            data_scope=DataScope.HOSTNAME,
            fields=("host name", "server network address", "time of request"),
            purpose="Find out whether the host exists and is public",
            retention_notice=retention_notice,
        )

    def run(self, target: Target, context: ToolContext) -> list[Observation]:
        try:
            addresses = lookup(self._resolver, target.host, context.timeout_seconds)
        except OutboundError as error:
            return [
                Observation(
                    error.status,
                    error.reason,
                    context.now(),
                    reason_code=error.code,
                    transient=error.transient,
                )
            ]
        return [
            Observation(
                CheckStatus.COMPLETED,
                "The host name resolves.",
                context.now(),
                DnsResult(addresses=addresses),
            )
        ]
