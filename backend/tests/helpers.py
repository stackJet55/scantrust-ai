"""Shared test tools: synthetic QR images, evidence and a small API client."""

import base64
import io
import json
import struct
import zlib

import cv2
import numpy as np
from fastapi.testclient import TestClient
from PIL import Image

from app.contracts.actions import CheckStatus, CheckType, DisclosureDecision
from app.contracts.evidence import (
    CertificateResult,
    Evidence,
    HttpResponse,
    RegistrationResult,
    ReputationResult,
    TargetScope,
)
from app.contracts.inputs import StartInvestigationRequest
from app.contracts.records import InvestigationRecord
from app.services.consent import options_for, record_decisions
from app.services.lifecycle import Lifecycle
from app.storage.repository import InMemoryRepository
from app.tools.targets import TargetBook
from app.tools.urls import inspect_url, parse_url

PREFIX = "/api/v1"


def qr_pixels(*payloads: str, size: int = 320) -> np.ndarray:
    encoder = cv2.QRCodeEncoder.create()
    tiles = []
    for payload in payloads:
        code = cv2.copyMakeBorder(
            encoder.encode(payload), 4, 4, 4, 4, cv2.BORDER_CONSTANT, value=255
        )
        tiles.append(cv2.resize(code, (size, size), interpolation=cv2.INTER_NEAREST))
    return np.hstack(tiles)


def image_bytes(pixels: np.ndarray, image_format: str = "PNG") -> bytes:
    buffer = io.BytesIO()
    Image.fromarray(pixels).save(buffer, image_format)
    return buffer.getvalue()


def qr_png(*payloads: str) -> bytes:
    return image_bytes(qr_pixels(*payloads))


def grown(image: bytes, size: int) -> bytes:
    """The same picture in a valid file of exactly this size, filled up with metadata."""
    missing = size - len(image)
    if image.startswith(b"\x89PNG"):
        body = b"teXt" + bytes(missing - 12)
        chunk = struct.pack(">I", missing - 12) + body + struct.pack(">I", zlib.crc32(body))
        return image[:-12] + chunk + image[-12:]
    if image.startswith(b"RIFF"):
        filled = image + b"EXIF" + struct.pack("<I", missing - 8) + bytes(missing - 8)
        return b"RIFF" + struct.pack("<I", size - 8) + filled[8:]
    comments = b""
    while missing:
        # A JPEG comment holds at most 65,533 bytes, and at least its own header must remain.
        part = missing if missing <= 65_537 else min(65_537, missing - 4)
        comments += b"\xff\xfe" + struct.pack(">H", part - 2) + bytes(part - 4)
        missing -= part
    return image[:2] + comments + image[2:]


class Api:
    def __init__(self, client) -> None:
        self.client = client
        self.token = client.post(f"{PREFIX}/sessions").json()["token"]

    def call(self, method: str, path: str, **kwargs):
        headers = {"Authorization": f"Bearer {self.token}"}
        return self.client.request(method, f"{PREFIX}{path}", headers=headers, **kwargs)

    def preview(self, url: str) -> dict:
        response = self.call("POST", "/preview/url", json={"url": url})
        assert response.status_code == 200, response.text
        return response.json()

    def upload(self, image: bytes, content_type: str = "image/png", **kwargs):
        files = {"file": ("qr", image, content_type)}
        return self.call("POST", "/preview/image", files=files, **kwargs)

    def start(self, preview: dict, allow=lambda option: True, candidate=0, key="key-00000001"):
        chosen = preview["candidates"][candidate]
        return self.call(
            "POST",
            "/investigations",
            json={
                "preview_id": preview["preview_id"],
                "candidate_id": chosen["candidate_id"],
                "idempotency_key": key,
                "grants": decisions(chosen["disclosures"], allow),
            },
        )

    def status(self, investigation_id: str) -> dict:
        return self.call("GET", f"/investigations/{investigation_id}").json()

    def answer(self, state: dict, allow=lambda option: True):
        pending = state["pending_consent"]
        return self.call(
            "POST",
            f"/investigations/{state['investigation_id']}/consent",
            json={
                "request_id": pending["request_id"],
                "revision": state["revision"],
                "decisions": decisions(pending["options"], allow),
            },
        )

    def investigate(self, url: str, allow=lambda option: True) -> dict:
        """Run to the end, answering every permission request, and return the report."""
        response = self.start(self.preview(url), allow)
        assert response.status_code == 202, response.text
        investigation_id = response.json()["investigation_id"]
        while (state := self.status(investigation_id))["status"] == "awaiting_consent":
            assert self.answer(state, allow).status_code == 200
        assert state["status"] == "completed"
        return self.call("GET", f"/investigations/{investigation_id}/report").json()


class FunctionUrl:
    """Sends requests as the events a function URL creates (payload format 2.0)."""

    class Answer:
        def __init__(self, result: dict) -> None:
            self.status_code = result["statusCode"]
            self.headers = result["headers"]
            self.text = result.get("body", "")

        def json(self):
            return json.loads(self.text)

    def __init__(self, handler) -> None:
        self._handler = handler
        # Only used to encode a request the way an HTTP client does.
        self._encoder = TestClient(lambda *_: None, base_url="https://api.example")

    def request(self, method: str, path: str, **kwargs):
        request = self._encoder.build_request(method, path, **kwargs)
        event = {
            "version": "2.0",
            "routeKey": "$default",
            "rawPath": request.url.path,
            "rawQueryString": request.url.query.decode(),
            "headers": dict(request.headers),
            "requestContext": {
                "http": {
                    "method": method,
                    "path": request.url.path,
                    "protocol": "HTTP/1.1",
                    "sourceIp": "203.0.113.7",
                    "userAgent": "test",
                },
                "stage": "$default",
            },
            "body": base64.b64encode(request.read()).decode(),
            "isBase64Encoded": True,
        }
        return self.Answer(self._handler(event, None))

    def post(self, path: str, **kwargs):
        return self.request("POST", path, **kwargs)


def decisions(options: list[dict], allow) -> list[dict]:
    return [
        {"disclosure_id": o["disclosure_id"], "decision": "allow" if allow(o) else "deny"}
        for o in options
    ]


def started_record(
    registry, references, policy, clock, url: str, *more: str, deny=()
) -> InvestigationRecord:
    """A scan about to run. Every recipient is allowed on `url` and on the sites of `more`, except
    the (provider, site) pairs in `deny`."""
    service = Lifecycle(InMemoryRepository(), registry, references, policy, clock)
    session = service.authenticate(service.create_session().token)
    preview = service.preview_url(session, url)
    record = service.start(
        session,
        StartInvestigationRequest(
            preview_id=preview.preview_id, candidate_id="cnd-01", idempotency_key="key-00000001"
        ),
    )
    book = TargetBook([], policy, references)
    options = [o for u in (url, *more) for o in options_for(registry, book.add_url(u))]
    refused = {o.disclosure_id for o in options if (o.provider_id, o.target_scope) in deny}
    answers = [
        DisclosureDecision(
            disclosure_id=o.disclosure_id,
            decision="deny" if o.disclosure_id in refused else "allow",
        )
        for o in options
    ]
    record.consents = record_decisions(options, answers, clock())
    return record


def rule(report: dict, rule_id: str) -> dict:
    return next(r for r in report["rules"] if r["rule_id"] == rule_id)


class Case:
    """Builds targets and evidence directly, for tests of the policy engine alone."""

    def __init__(self, policy, references, now) -> None:
        self.policy, self.references, self.now = policy, references, now
        self.targets, self.evidence = [], []
        self.book = TargetBook(self.targets, policy, references)

    def url(self, raw: str, inspect: bool = True):
        target = self.book.add_url(raw)
        if inspect:
            features = inspect_url(parse_url(raw), self.policy, self.references)
            self.add(target, CheckType.LOCAL_INSPECTION, features, source="local")
            self.book.add_domain(target)
        return target

    def add(self, target, check, value, *, source="probe", group=None, at=None):
        self.evidence.append(
            Evidence(
                evidence_id=f"ev-{len(self.evidence) + 1:03d}",
                action_id="act-001",
                investigation_id="inv-test",
                target_id=target.target_id,
                scope=target.scope,
                check=check,
                source=source,
                independence_group=group,
                observed_at=at or self.now,
                status=CheckStatus.COMPLETED,
                value=value,
                reason="test",
            )
        )

    def answers(self, target, status=200, to=None):
        if target.value.startswith("https"):
            self.add(target, CheckType.DESTINATION, CertificateResult(valid=True))
        value = HttpResponse(
            status_code=status,
            is_redirect=to is not None,
            location_target_id=to.target_id if to else None,
        )
        self.add(target, CheckType.DESTINATION, value)

    def lookup(self, target, result, source="a", group="feed-1", at=None):
        value = ReputationResult(result=result)
        self.add(target, CheckType.REPUTATION, value, source=source, group=group, at=at)

    def registered(self, target, at, source="rdap"):
        domain = next(
            t
            for t in self.targets
            if t.scope == TargetScope.DOMAIN and t.value == target.registrable_domain
        )
        self.add(domain, CheckType.REGISTRATION, RegistrationResult(registered_at=at),
                 source=source)  # fmt: skip
