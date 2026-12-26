"""A stand-in for Gemini. Each answer is a function of what the adapter just sent."""

import json
from collections.abc import Callable

from google.genai import types

from app.agent.context import Planner
from app.agent.gemini import Conversation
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


def call(name: str, call_id: str = "call-1", **arguments) -> types.Part:
    return types.Part(function_call=types.FunctionCall(id=call_id, name=name, args=arguments))


def reply(*parts: types.Part, finish: str = "STOP") -> types.GenerateContentResponse:
    content = types.Content(role="model", parts=list(parts))
    return types.GenerateContentResponse(
        candidates=[types.Candidate(content=content, finish_reason=finish)]
    )


def situation(contents: list[types.Content]) -> dict:
    """The latest view, wherever the message carries it."""
    last = contents[-1].parts[-1]
    if last.text:
        return json.loads(last.text)
    return last.function_response.response["situation"]


def request_for(option: dict, *evidence: str, call_id: str = "call-1", **changes) -> types.Part:
    """A well-formed call for one entry of `permitted_checks`."""
    arguments = {
        "target_id": option["target_id"],
        "provider_id": option["provider_id"],
        "trigger_evidence_ids": list(evidence),
        "purpose": PURPOSE,
    } | changes
    return call(option["function"], call_id, **arguments)


def last_first(view: dict) -> types.GenerateContentResponse:
    """A sensible model that wants everything, in the opposite of the fixed order."""
    calls = []
    for number, option in enumerate(reversed(view["permitted_checks"])):
        target = next(t for t in view["targets"] if t["target_id"] == option["target_id"])
        about = {target["target_id"], *target.get("addresses", [])}
        evidence = next(f["evidence_id"] for f in view["facts"] if f["target_id"] in about)
        calls.append(request_for(option, evidence, call_id=f"call-{number}"))
    return reply(*calls)


def one_at_a_time(view: dict) -> types.GenerateContentResponse:
    """The same preferences, waiting for each result before the next request."""
    return reply(last_first(view).candidates[0].content.parts[0])


class FakeModel:
    """Plays `client.models`. Answers are used in order, then the last one repeats."""

    def __init__(self, *answers: Callable[[dict], types.GenerateContentResponse]) -> None:
        self.answers = list(answers)
        self.requests: list[dict] = []

    @property
    def models(self) -> "FakeModel":
        return self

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
