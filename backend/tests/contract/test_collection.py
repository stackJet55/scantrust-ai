"""P3-06: docs/api/demo.http can be sent from top to bottom and does what its headings say."""

import re
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tests.contract.test_contract import DOCS, OPERATIONS, is_route

COLLECTION = DOCS / "demo.http"


def replay(client, collection: Path) -> Iterator[tuple[str, object]]:
    """Sends each request like the VS Code extension "REST Client", as far as this file uses it."""
    text = collection.read_text(encoding="utf-8")
    variables = dict(re.findall(r"^@(\w+) = (.+)$", text, re.MULTILINE))
    answers: dict[str, dict] = {}

    def value(reference: re.Match) -> str:
        name, _, path = reference[1].partition(".response.body.$.")
        if not path:
            return variables[name]
        found = answers[name]
        for key in re.findall(r"\w+", path):
            found = found[int(key) if key.isdigit() else key]
        return str(found)

    for block in re.split(r"^###.*\n", text, flags=re.MULTILINE)[1:]:
        head, _, body = re.sub(r"\{\{(.+?)\}\}", value, block).partition("\n\n")
        name = re.search(r"^# @name (\w+)$", head, re.MULTILINE)
        request, *headers = [line for line in head.splitlines() if not line.startswith("#")]
        method, url = request.split(" ")
        lines = [
            (collection.parent / line[2:]).read_bytes() if line.startswith("< ") else line.encode()
            for line in body.rstrip("\n").split("\n")
        ]
        response = client.request(
            method,
            url,
            headers=dict(h.split(": ", 1) for h in headers),
            content=b"\r\n".join(lines),
        )
        if name:
            answers[name[1]] = response.json()
        yield method, response


@pytest.fixture
def sent(app):
    return list(replay(TestClient(app), COLLECTION))


def test_every_request_succeeds_and_no_route_is_missing(sent):
    assert [r.status_code for _, r in sent] == [
        200, 201, 200, 202, 200, 200, 200, 200, 202, 200, 204, 204,
    ]  # fmt: skip
    for method, template, _ in OPERATIONS:
        assert any(m == method and is_route(r.request.url.path, template) for m, r in sent), (
            template
        )


def test_the_headings_are_true(sent):
    paused, report, image, stopped = (sent[n][1].json() for n in (4, 6, 7, 9))
    assert paused["status"] == "awaiting_consent"
    assert report["verdict"]["verdict"] == "Inconclusive"
    assert [c["selectable"] for c in image["candidates"]] == [False, True]
    assert (stopped["status"], stopped["report_available"]) == ("cancelled", True)
