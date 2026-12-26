"""The list of known targets. Checks may only ever run against these."""

from app.contracts.evidence import TargetScope
from app.contracts.inputs import Target
from app.policy.loader import Policy
from app.policy.references import References
from app.tools.urls import parse_url


class TargetBook:
    """Adds targets to `targets` in place, once per distinct comparison value."""

    def __init__(self, targets: list[Target], policy: Policy, references: References) -> None:
        self.targets = targets
        self._policy = policy
        self._references = references

    def add_url(self, raw: str) -> Target:
        """Raises UrlRejected when the address is not one we can analyse."""
        url = parse_url(raw, max_characters=self._policy.limits.url_max_characters)
        suffixes = self._references.suffixes
        registrable = suffixes.split(url.host).registrable if suffixes and not url.is_ip else None
        return self._add(
            TargetScope.URL, url.comparison, raw, url.masked, url.host, registrable, url.is_ip
        )

    def add_host(self, url: Target) -> Target:
        return self._add(
            TargetScope.HOST, url.host, url.host, url.host, url.host,
            url.registrable_domain, url.is_ip,
        )  # fmt: skip

    def add_domain(self, url: Target) -> Target | None:
        domain = url.registrable_domain
        if domain is None:
            return None
        return self._add(TargetScope.DOMAIN, domain, domain, domain, domain, domain, False)

    def _add(self, scope: TargetScope, value: str, raw: str, masked: str, host: str,
             registrable: str | None, is_ip: bool) -> Target:  # fmt: skip
        for target in self.targets:
            if target.scope == scope and target.value == value:
                return target
        target = Target(
            target_id=f"tgt-{len(self.targets) + 1:03d}",
            scope=scope,
            raw=raw,
            value=value,
            masked=masked,
            host=host,
            registrable_domain=registrable,
            is_ip=is_ip,
        )
        self.targets.append(target)
        return target
