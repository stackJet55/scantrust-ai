"""Write the OpenAPI schema and example responses to docs/api.

Run from backend/:  python -m scripts.export_contract [--check]
--check changes nothing and exits 1 when the committed files are out of date.
"""

import itertools
import json
import sys
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

from fastapi.testclient import TestClient
from google.genai import errors

from app.agent.gemini import Conversation
from app.agent.simulated import last_first, reply
from app.config import Settings
from app.main import create_app
from tests.fake_model import FakeModel, request_for

BACKEND = Path(__file__).resolve().parents[1]
DOCS = BACKEND.parent / "docs" / "api"
SCENARIO = BACKEND / "tests" / "fixtures" / "scenarios" / "demo.json"
IMAGE = BACKEND.parent / "frontend" / "e2e" / "fixtures" / "mixed-payment-and-web.png"
API = "/api/v1"
SHORT = "https://bit.ly/qr-demo"


class Recorder:
    """Uses the API like a client and keeps the answers that get a name as examples."""

    def __init__(self, model: Callable | None = None) -> None:
        counter = itertools.count(1)
        self.app = create_app(
            Settings("test", SCENARIO, gemini_enabled=model is not None),
            clock=lambda: datetime(2026, 12, 26, 12, 0, tzinfo=UTC),
            id_factory=lambda prefix: f"{prefix}-example-{next(counter):03d}",
        )
        if model:
            registry = self.app.state.lifecycle.registry
            registry.planner = replace(
                registry.planner,
                converse=lambda: Conversation(FakeModel(model), "simulated").ask,
            )
        self.client = TestClient(self.app)
        self.examples: dict[str, dict] = {}
        self.headers: dict[str, str] = {}

    def call(
        self, method: str, path: str, body: dict | None = None, name: str | None = None, **sent
    ):
        response = self.client.request(
            method, API + path, headers=self.headers, **sent or {"json": body}
        )
        payload = response.json() if response.content else None
        if name:
            shown = json.loads(json.dumps(payload))
            if shown and "token" in shown:
                shown["token"] = "<session token>"  # noqa: S105
            if shown and "error" in shown:
                shown["error"]["request_id"] = "req-example"
            self.examples[name] = {
                "request": {"method": method, "path": API + path, "body": body},
                "response": {"status": response.status_code, "body": shown},
            }
        return payload

    def upload(self, description: str, data: bytes, name: str) -> None:
        files = {"file": ("qr.png", data, "image/png")}
        body = {"multipart/form-data": {"file": description}}
        self.call("POST", "/preview/image", body, name, files=files)

    def new_session(self, name: str | None = None) -> None:
        self.headers = {}
        token = self.call("POST", "/sessions", name=name)["token"]
        self.headers = {"Authorization": f"Bearer {token}"}

    def scan(self, url: str, allow: bool = True, **names: str) -> None:
        """One scan to its end. Every name keeps the answer of that step."""

        def answers(options: list[dict]) -> list[dict]:
            decision = "allow" if allow else "deny"
            return [{"disclosure_id": o["disclosure_id"], "decision": decision} for o in options]

        preview = self.call("POST", "/preview/url", {"url": url}, names.get("preview"))
        candidate = preview["candidates"][0]
        started = self.call(
            "POST",
            "/investigations",
            {
                "preview_id": preview["preview_id"],
                "candidate_id": candidate["candidate_id"],
                "grants": answers(candidate["disclosures"]),
                "idempotency_key": "example-key-1",
            },
            names.get("started"),
        )
        path = f"/investigations/{started['investigation_id']}"
        state = self.call("GET", path, name=names.get("paused"))
        if "cancelled" in names:
            self.call("GET", f"{path}/report", name=names.get("too_early"))
            self.call("POST", f"{path}/cancel", name=names["cancelled"])
        elif state["status"] == "awaiting_consent":
            pending = state["pending_consent"]
            body = {
                "request_id": pending["request_id"],
                "revision": state["revision"],
                "decisions": answers(pending["options"]),
            }
            self.call("POST", f"{path}/consent", body, names.get("answered"))
        self.call("GET", path, name=names.get("finished"))
        self.call("GET", f"{path}/report", name=names.get("report"))


def record_without_model() -> Recorder:
    recorder = Recorder()
    recorder.call("GET", "/health", name="health")
    recorder.new_session("session-create")
    recorder.scan(
        SHORT,
        preview="preview-url",
        started="investigation-start",
        paused="investigation-awaiting-consent",
        answered="investigation-consent",
        finished="investigation-completed",
        report="report-suspicious",
    )
    recorder.scan("https://bit.ly/confirmed", report="report-high-risk")
    recorder.scan("https://www.example.com/", report="report-no-strong-warning")
    recorder.scan("https://www.example.com/", allow=False, report="report-all-declined")
    recorder.upload(IMAGE.name, IMAGE.read_bytes(), "preview-image")
    recorder.scan(SHORT, too_early="error-not-finished", cancelled="investigation-cancelled")
    recorder.call("POST", "/preview/url", {"url": "tel:12345"}, "error-unsupported-scheme")
    recorder.upload("a text file", b"not an image", "error-not-an-image")
    recorder.upload("an image of 10,485,761 bytes", bytes(10_485_761), "error-file-too-large")
    recorder.call("GET", "/investigations/inv-unknown", name="error-not-found")
    recorder.headers = {}
    recorder.call("GET", "/investigations/inv-unknown", name="error-no-session")
    return recorder


def invented_target(view: dict):
    return reply(request_for(view["permitted_checks"][0], "ev-001", target_id="tgt-999"))


def out_of_service(view: dict):
    raise errors.ServerError(503, {})


def record_with_model() -> dict[str, dict]:
    """What changes for a client when the optional planning model is switched on."""
    helpful, confused, down = map(Recorder, (last_first, invented_target, out_of_service))
    helpful.call("GET", "/health", name="model-health")
    for recorder in (helpful, confused, down):
        recorder.new_session()
    helpful.scan(SHORT, preview="model-preview-url", finished="model-suggestions-accepted")
    confused.scan(SHORT, finished="model-suggestions-refused")
    down.scan(SHORT, finished="model-out-of-service")
    return helpful.examples | confused.examples | down.examples


def build() -> dict[str, str]:
    plain = record_without_model()
    files = {"openapi.json": plain.app.openapi()}
    examples = plain.examples | record_with_model()
    files |= {f"examples/{name}.json": body for name, body in examples.items()}
    return {
        name: json.dumps(body, indent=2, ensure_ascii=False) + "\n" for name, body in files.items()
    }


def main() -> int:
    files = build()
    if "--check" in sys.argv[1:]:
        stale = [
            name
            for name, text in files.items()
            if not (DOCS / name).is_file() or (DOCS / name).read_text(encoding="utf-8") != text
        ]
        if stale:
            print("Out of date:", ", ".join(stale))
            print("Run: python -m scripts.export_contract")
        return 1 if stale else 0
    for name, text in files.items():
        (DOCS / name).parent.mkdir(parents=True, exist_ok=True)
        (DOCS / name).write_text(text, encoding="utf-8")
    print(f"Wrote {len(files)} files to {DOCS}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
