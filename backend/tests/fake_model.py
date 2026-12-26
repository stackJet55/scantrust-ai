"""Models for tests. Each answer is a function of what the adapter just sent."""

import json
from collections.abc import Callable

from google.genai import types

from app.agent.context import Planner
from app.agent.gemini import Conversation
from app.agent.simulated import SimulatedModel, call, last_first, reply, situation
from app.contracts.actions import DataScope
from app.tools.base import ProviderInfo
from tests.fake_network import http

INFO = ProviderInfo(
    "test-model", "Test model", DataScope.INVESTIGATION_FACTS, ("codes",), "Suggest", "Nothing",
    simulated=True,
)  # fmt: skip
PURPOSE = "Check the age of the newly observed domain."


def planner(propose: Callable) -> Planner:
    """The planning interface alone, without any model messages."""
    return Planner(INFO, lambda: lambda view, timeout, clock: propose(view))


def request_for(option: dict, *evidence: str, call_id: str = "call-1", **changes) -> types.Part:
    """A well-formed call for one entry of `permitted_checks`."""
    arguments = {
        "target_id": option["target_id"],
        "provider_id": option["provider_id"],
        "trigger_evidence_ids": list(evidence),
        "purpose": PURPOSE,
    } | changes
    return call(option["function"], call_id, **arguments)


def one_at_a_time(view: dict) -> types.GenerateContentResponse:
    """The preferences of `last_first`, waiting for each result before the next request."""
    return reply(last_first(view).candidates[0].content.parts[0])


class FakeModel(SimulatedModel):
    """Answers are used in order, then the last one repeats."""

    def __init__(self, *answers: Callable[[dict], types.GenerateContentResponse]) -> None:
        self.answers = list(answers)
        self.requests: list[dict] = []

    def generate_content(self, *, model: str, contents: list, config) -> object:
        self.requests.append({"model": model, "contents": contents, "config": config})
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        return answer(situation(contents))

    def planner(self) -> Planner:
        return Planner(INFO, lambda: Conversation(self, "test-model-id").ask)  # type: ignore[arg-type]

    def serve(self, host: str, request: bytes) -> bytes:
        """The same answers over HTTP, for tests that go through the real SDK."""
        body = json.loads(request.partition(b"\r\n\r\n")[2])
        contents = [types.Content.model_validate(c) for c in body["contents"]]
        answer = self.generate_content(model="", contents=contents, config=None)
        return http(200, body=answer.model_dump_json(exclude_none=True, by_alias=True).encode())
