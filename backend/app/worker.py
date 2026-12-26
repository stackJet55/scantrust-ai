"""Run stored investigations, in the API process or as a process of its own.

Standalone:  python -m app.worker
Several can run side by side. The database decides who holds each scan.
"""

import logging
import secrets
import signal
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime

from app.agent.orchestrator import Orchestrator
from app.contracts.records import InvestigationRecord
from app.contracts.reports import TERMINAL
from app.policy.references import References
from app.services.events import Event, EventLog, InMemoryEvents, record_safely
from app.services.expiry import finish_overdue
from app.services.quotas import InMemoryQuotas, QuotaStore
from app.storage.cleanup import sweep, sweep_diagnostics
from app.storage.repository import RecordGone, Repository, StaleWrite, StorageUnavailable
from app.tools.base import ToolRegistry

log = logging.getLogger(__name__)


@dataclass
class Worker:
    repository: Repository
    registry: ToolRegistry
    references: References
    clock: Callable[[], datetime]
    quotas: QuotaStore = field(default_factory=InMemoryQuotas)
    events: EventLog = field(default_factory=InMemoryEvents)
    lease_seconds: float = 20
    heartbeat_seconds: float = 5
    sleep: Callable[[float], None] = time.sleep

    def run(self, investigation_id: str) -> bool:
        """Claim and run one scan. False means there was nothing to do, so replays are harmless."""
        return self._run(investigation_id) is not None

    def run_next(self) -> str | None:
        """Claim and run the oldest ready scan."""
        return self._run(None)

    def _run(self, investigation_id: str | None) -> str | None:
        lease_id = secrets.token_hex(16)
        record = self.repository.claim(lease_id, self.clock(), self.lease_seconds, investigation_id)
        if record is None:
            return None
        orchestrator = Orchestrator(
            self.registry,
            self.references,
            self.clock,
            lambda r: self.repository.save_investigation(r, self.clock(), lease_id),
            quotas=self.quotas,
            events=self.events,
            sleep=self.sleep,
        )
        try:
            with self._heartbeat(record.investigation_id, lease_id):
                orchestrator.run(record)
        except (RecordGone, StaleWrite, StorageUnavailable) as error:
            # Cancelled, cleared, claimed elsewhere or unreachable. Whatever we held is dropped.
            # If the scan still exists, its lease runs out and it is picked up again.
            log.info(
                "worker_stopped id=%s reason=%s", record.investigation_id, type(error).__name__
            )
            return None
        self._report(record)
        return record.investigation_id

    def _report(self, record: InvestigationRecord) -> None:
        if record.status in TERMINAL:
            now = self.clock()
            event = Event(
                now,
                record.status.value,
                record.stop_reason.value if record.stop_reason else None,
                investigation_id=record.investigation_id,
                policy_version=record.policy.version,
                duration_ms=int((now - record.started_at).total_seconds() * 1000),
            )
            record_safely(self.events, event)

    @contextmanager
    def _heartbeat(self, investigation_id: str, lease_id: str) -> Iterator[None]:
        """Keep the lease while a check is running. Losing it makes the next save fail."""
        done = threading.Event()

        def beat() -> None:
            while not done.wait(self.heartbeat_seconds):
                try:
                    if not self.repository.renew(
                        investigation_id, lease_id, self.clock(), self.lease_seconds
                    ):
                        return
                except StorageUnavailable:
                    continue

        thread = threading.Thread(target=beat, name="heartbeat", daemon=True)
        thread.start()
        try:
            yield
        finally:
            done.set()
            thread.join()


@dataclass
class WorkerLoop:
    """The standalone process: poll for work, finish overdue scans and delete expired data."""

    worker: Worker
    poll_seconds: float = 1
    cleanup_seconds: float = 60
    retention_days: int = 7
    stop: threading.Event = field(default_factory=threading.Event)
    _next_cleanup: float = field(default=0, init=False)

    def run(self) -> None:
        """Until `stop` is set. Housekeeping has its own thread, so a long scan cannot delay it."""
        housekeeping = threading.Thread(target=self._repeat, args=(self.housekeep,), daemon=True)
        housekeeping.start()
        self._repeat(self.work)
        housekeeping.join()

    def work(self) -> bool:
        return self.worker.run_next() is not None

    def housekeep(self) -> bool:
        now = self.worker.clock()
        finish_overdue(self.worker.repository, now)
        if time.monotonic() >= self._next_cleanup:
            sweep(self.worker.repository, now)
            sweep_diagnostics(self.worker.events, self.worker.quotas, now, self.retention_days)
            self._next_cleanup = time.monotonic() + self.cleanup_seconds
        return False

    def _repeat(self, step: Callable[[], bool]) -> None:
        while not self.stop.is_set():
            busy = False
            try:
                busy = step()
            except Exception as error:
                # One bad round must not end the process. The text could hold private data.
                log.error("worker_round_failed error=%s", type(error).__name__)
            if not busy:
                self.stop.wait(self.poll_seconds)


def main() -> None:
    from app.config import Settings
    from app.wiring import build_worker, build_worker_loop

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    settings = Settings.from_env()
    if settings.worker_mode != "standalone":
        raise SystemExit("Set WORKER_MODE=standalone to run a separate worker.")
    loop = build_worker_loop(settings, build_worker(settings))
    for name in (signal.SIGTERM, signal.SIGINT):
        signal.signal(name, lambda *_: loop.stop.set())
    log.info("worker_started")
    loop.run()
    log.info("worker_finished")


if __name__ == "__main__":
    main()
