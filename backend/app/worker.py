"""Resume one investigation by ID."""

import logging
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from app.agent.orchestrator import Orchestrator
from app.policy.references import References
from app.storage.repository import RecordGone, Repository, StaleWrite
from app.tools.base import ToolRegistry

log = logging.getLogger(__name__)


@dataclass
class Worker:
    repository: Repository
    registry: ToolRegistry
    references: References
    clock: Callable[[], datetime]
    lease_seconds: float = 100  # longer than any scan until leases are renewed (P2-04)

    def run(self, investigation_id: str) -> bool:
        """Claim and run. Returns False when there is nothing to do, so replays are harmless."""
        try:
            lease_id = secrets.token_hex(16)
            record = self.repository.claim(
                lease_id, self.clock(), self.lease_seconds, investigation_id
            )
            if record is None:
                return False
            Orchestrator(
                self.registry,
                self.references,
                self.clock,
                lambda r: self.repository.save_investigation(r, self.clock(), lease_id),
            ).run(record)
        except (RecordGone, StaleWrite):
            # Cancelled, cleared or claimed elsewhere. Whatever we held is dropped.
            log.info("worker_stopped id=%s", investigation_id)
            return False
        return True
