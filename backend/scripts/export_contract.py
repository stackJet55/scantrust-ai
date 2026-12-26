"""Write the OpenAPI schema and example responses to docs/api.

Run from backend/:  python -m scripts.export_contract [--check]
--check changes nothing and exits 1 when the committed files are out of date.
"""

import itertools
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app

BACKEND = Path(__file__).resolve().parents[1]
DOCS = BACKEND.parent / "docs" / "api"
SCENARIO = BACKEND / "tests" / "fixtures" / "scenarios" / "demo.json"
API = "/api/v1"


class Recorder:
    def __init__(self) -> None:
        counter = itertools.count(1)
        app = create_app(
            Settings("test", SCENARIO),
            clock=lambda: datetime(2026, 12, 26, 12, 0, tzinfo=UTC),
            id_factory=lambda prefix: f"{prefix}-example-{next(counter):03d}",
        )
        self.client = TestClient(app)
        self.schema = app.openapi()
        self.examples: dict[str, dict] = {}
        self.headers: dict[str, str] = {}

    def call(self, method: str, path: str, body: dict | None = None, name: str | None = None):
        response = self.client.request(method, API + path, json=body, headers=self.headers)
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

    def new_session(self, name: str | None = None) -> None:
        self.headers = {}
        token = self.call("POST", "/sessions", name=name)["token"]
        self.headers = {"Authorization": f"Bearer {token}"}

    def scan(self, url: str, name: str, allow: bool = True, detail: bool = False) -> None:
        def answers(options: list[dict]) -> list[dict]:
            decision = "allow" if allow else "deny"
            return [{"disclosure_id": o["disclosure_id"], "decision": decision} for o in options]

        def label(text: str) -> str | None:
            return text if detail else None

        preview = self.call("POST", "/preview/url", {"url": url}, label("preview-url"))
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
            label("investigation-start"),
        )
        path = f"/investigations/{started['investigation_id']}"
        state = self.call("GET", path, name=label("investigation-awaiting-consent"))
        if state["status"] == "awaiting_consent":
            pending = state["pending_consent"]
            body = {
                "request_id": pending["request_id"],
                "revision": state["revision"],
                "decisions": answers(pending["options"]),
            }
            self.call("POST", f"{path}/consent", body, label("investigation-consent"))
            self.call("GET", path, name=label("investigation-completed"))
        self.call("GET", f"{path}/report", name=name)


def build() -> dict[str, str]:
    recorder = Recorder()
    recorder.call("GET", "/health", name="health")
    recorder.new_session("session-create")
    recorder.scan("https://bit.ly/qr-demo", "report-suspicious", detail=True)
    recorder.scan("https://bit.ly/confirmed", "report-high-risk")
    recorder.scan("https://www.example.com/", "report-no-strong-warning")
    recorder.scan("https://www.example.com/", "report-all-declined", allow=False)
    recorder.call("POST", "/preview/url", {"url": "tel:12345"}, "error-unsupported-scheme")
    files = {"openapi.json": recorder.schema}
    files |= {f"examples/{name}.json": body for name, body in recorder.examples.items()}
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
