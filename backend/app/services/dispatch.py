"""Hand an investigation to a worker. Phase 2 replaces this with an asynchronous invoke."""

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
