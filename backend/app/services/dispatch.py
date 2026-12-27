"""Hand a stored investigation to a worker."""

import json
import logging
from typing import Any, Protocol

from starlette.background import BackgroundTasks

from app.worker import Worker

log = logging.getLogger(__name__)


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


class LambdaDispatcher:
    """Calls the worker function without waiting for it. The event names the scan, nothing else."""

    def __init__(self, client: Any, function: str) -> None:
        self._client = client
        self._function = function

    def dispatch(self, investigation_id: str, background: BackgroundTasks) -> None:
        self.send(investigation_id)

    def send(self, investigation_id: str) -> bool:
        """Whether AWS accepted the call."""
        event = json.dumps({"investigation_id": investigation_id})
        try:
            self._client.invoke(FunctionName=self._function, InvocationType="Event", Payload=event)
        except Exception as error:
            # The scan is stored, so the start still counts. Maintenance calls the worker again.
            answer = getattr(error, "response", {}).get("Error", {})
            reason = answer.get("Code", type(error).__name__)
            log.error("dispatch_failed id=%s reason=%s", investigation_id, reason)
            return False
        return True
