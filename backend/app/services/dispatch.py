"""Hand a stored investigation to a worker."""

from typing import Protocol

from fastapi import BackgroundTasks

from app.worker import Worker


class Dispatcher(Protocol):
    def dispatch(self, investigation_id: str, background: BackgroundTasks) -> None: ...


class LocalDispatcher:
    """Runs the worker in this process after the response has been sent."""

    def __init__(self, worker: Worker) -> None:
        self._worker = worker

    def dispatch(self, investigation_id: str, background: BackgroundTasks) -> None:
        background.add_task(self._worker.run, investigation_id)


class QueueDispatcher:
    """The scan was queued in the transaction that stored it. A separate worker picks it up."""

    def dispatch(self, investigation_id: str, background: BackgroundTasks) -> None:
        pass
