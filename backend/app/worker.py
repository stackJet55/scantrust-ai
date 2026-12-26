"""Resume one investigation by ID."""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from app.agent.orchestrator import Orchestrator
from app.contracts.reports import InvestigationStatus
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

    def run(self, investigation_id: str) -> bool:
        """Claim and run. Returns False when there is nothing to do, so replays are harmless."""
        try:
            record = self.repository.get_investigation(investigation_id)
            ready = record.status in (InvestigationStatus.QUEUED, InvestigationStatus.RUNNING)
            if record.claimed or not ready:
                return False
            record.claimed = True
            record.status = InvestigationStatus.RUNNING
            self.repository.save_investigation(record)
            Orchestrator(
                self.registry, self.references, self.clock, self.repository.save_investigation
            ).run(record)
        except (RecordGone, StaleWrite):
            # Cancelled, cleared or claimed elsewhere. Whatever we held is dropped.
            log.info("worker_stopped id=%s", investigation_id)
            return False
        return True
