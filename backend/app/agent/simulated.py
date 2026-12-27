"""A stand-in for Gemini in local demos and tests. Settings allow it only with FIXTURE_SCENARIO.

It reads and writes the real message types, so everything except the network is the same.
"""

import json

from google.genai import types


def situation(contents: list[types.Content]) -> dict:
    """The latest view, wherever the message carries it."""
    last = contents[-1].parts[-1]
    if last.text:
        return json.loads(last.text)
    return last.function_response.response["situation"]


def call(name: str, call_id: str = "call-1", **arguments) -> types.Part:
    return types.Part(function_call=types.FunctionCall(id=call_id, name=name, args=arguments))


def reply(*parts: types.Part, finish: str = "STOP") -> types.GenerateContentResponse:
    content = types.Content(role="model", parts=list(parts))
    return types.GenerateContentResponse(
        candidates=[types.Candidate(content=content, finish_reason=finish)]
    )


def last_first(view: dict) -> types.GenerateContentResponse:
    """Everything on offer in the opposite of the fixed order, so that the difference shows."""
    calls = []
    for number, option in enumerate(reversed(view["permitted_checks"])):
        target = next(t for t in view["targets"] if t["target_id"] == option["target_id"])
        about = {target["target_id"], *target.get("addresses", [])}
        redirects = [f for f in view["facts"] if f.get("leads_to") in about]
        evidence = redirects + [f for f in view["facts"] if f["target_id"] in about]
        calls.append(
            call(
                option["function"],
                f"call-{number}",
                target_id=option["target_id"],
                provider_id=option["provider_id"],
                trigger_evidence_ids=[evidence[0]["evidence_id"]],
                purpose="It could answer an open question.",
            )
        )
    return reply(*calls)


class SimulatedModel:
    """Plays the SDK's client."""

    @property
    def models(self) -> "SimulatedModel":
        return self

    def generate_content(self, *, contents: list[types.Content], **_: object) -> object:
        return last_first(situation(contents))
