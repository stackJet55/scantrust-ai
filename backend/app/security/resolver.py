"""Name lookups through one named resolver. The machine's own resolver is never consulted."""

import time
from concurrent.futures import ThreadPoolExecutor
from typing import Protocol

import dns.exception
import dns.resolver

QUERY_SECONDS = 2.0
LOOKUP_SECONDS = 5.0


class LookupFailed(Exception):
    """`code` is one of nxdomain, no_addresses, resolver_timeout or resolver_failure."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class Resolver(Protocol):
    def addresses(self, host: str, timeout: float) -> list[str]:
        """Every IPv4 and IPv6 address. Raises LookupFailed when either answer is missing."""


class NamedResolver:
    def __init__(self, servers: tuple[str, ...]) -> None:
        self._dns = dns.resolver.Resolver(configure=False)
        self._dns.nameservers = list(servers)
        self._dns.timeout = QUERY_SECONDS

    def addresses(self, host: str, timeout: float) -> list[str]:
        ends = time.monotonic() + min(timeout, LOOKUP_SECONDS)
        # The final dot stops any search suffix from being tried.
        name = host.rstrip(".") + "."
        with ThreadPoolExecutor(2) as pool:
            answers = list(pool.map(lambda kind: self._query(name, kind, ends), ("A", "AAAA")))
        found = [address for answer in answers for address in answer]
        if not found:
            raise LookupFailed("no_addresses")
        return found

    def _query(self, name: str, kind: str, ends: float) -> list[str]:
        lifetime = ends - time.monotonic()
        if lifetime <= 0:
            raise LookupFailed("resolver_timeout")
        try:
            answer = self._dns.resolve(
                name, kind, search=False, raise_on_no_answer=False, lifetime=lifetime
            )
        except dns.resolver.NXDOMAIN:
            raise LookupFailed("nxdomain") from None
        except dns.exception.Timeout:
            raise LookupFailed("resolver_timeout") from None
        except (dns.exception.DNSException, OSError):
            raise LookupFailed("resolver_failure") from None
        return [record.address for record in answer.rrset or ()]
