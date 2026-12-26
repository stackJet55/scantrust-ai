"""Shared allowance per provider (FRD NFR-02). A request is charged before it is sent.

A charge is never returned. After a crash nobody can tell whether the provider saw the request,
so it stays counted.
"""

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from threading import Lock
from typing import Protocol

from app.tools.base import Quota

MINUTE = timedelta(minutes=1)


def day_of(now: datetime) -> datetime:
    """Daily allowances restart at 00:00 UTC. `now` is always UTC."""
    return now.replace(hour=0, minute=0, second=0, microsecond=0)


class QuotaStore(Protocol):
    def reserve(self, provider: str, quota: Quota, reservation_id: str, now: datetime) -> bool:
        """Charge one request, or return False when a limit is reached or the ID was used."""

    def settle(self, reservation_id: str) -> None:
        """Note that an answer arrived. The charge stays."""

    def block(self, provider: str, quota: Quota, until: datetime, now: datetime) -> None:
        """Stop until the time the provider gave, or the cautious guess made for it."""

    def purge(self, now: datetime) -> None: ...


@dataclass
class _Account:
    reservations: dict[str, datetime] = field(default_factory=dict)
    blocked_until: datetime | None = None


class InMemoryQuotas:
    def __init__(self) -> None:
        self._lock = Lock()
        self._accounts: dict[tuple[str, str], _Account] = {}

    def reserve(self, provider: str, quota: Quota, reservation_id: str, now: datetime) -> bool:
        with self._lock:
            account = self._accounts.setdefault((provider, quota.credential_alias), _Account())
            times = account.reservations.values()
            if (
                reservation_id in account.reservations
                or (account.blocked_until and account.blocked_until > now)
                or sum(t > now - MINUTE for t in times) >= quota.per_minute
                or sum(t >= day_of(now) for t in times) >= quota.per_day
            ):
                return False
            account.reservations[reservation_id] = now
            return True

    def settle(self, reservation_id: str) -> None:
        pass

    def block(self, provider: str, quota: Quota, until: datetime, now: datetime) -> None:
        with self._lock:
            account = self._accounts.setdefault((provider, quota.credential_alias), _Account())
            account.blocked_until = max(until, account.blocked_until or until)

    def purge(self, now: datetime) -> None:
        with self._lock:
            for account in self._accounts.values():
                account.reservations = {
                    k: t for k, t in account.reservations.items() if t >= day_of(now) - MINUTE
                }
