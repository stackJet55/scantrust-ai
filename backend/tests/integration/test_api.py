import gc
import tempfile
import tracemalloc
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pytest
from fastapi import BackgroundTasks

from app.contracts.inputs import StartInvestigationRequest
from app.storage.repository import RecordGone, StorageUnavailable
from tests.helpers import PREFIX, Api, decisions, grown, image_bytes, qr_pixels, qr_png

URL = "https://www.example.com/"


def error(response, status, code):
    assert response.status_code == status, response.text
    body = response.json()["error"]
    assert body["code"] == code
    assert body["request_id"].startswith("req-")
    return body


class HeldDispatcher:
    """Leaves investigations queued so tests can act before the worker does."""

    def dispatch(self, investigation_id: str, background: BackgroundTasks) -> None:
        pass


@pytest.fixture
def held(app):
    app.state.dispatcher = HeldDispatcher()
    return app


def test_health_needs_no_session(api, plain_api):
    health = api.client.get(f"{PREFIX}/health").json()
    assert health["fixture_mode"] and health["policy_version"] == "P1.1"
    plain = plain_api.client.get(f"{PREFIX}/health").json()
    assert plain["status"] == "degraded" and not plain["fixture_mode"]


def test_sessions(api):
    for headers in ({}, {"Authorization": "Bearer wrong"}, {"Authorization": "Basic x"}):
        response = api.client.post(f"{PREFIX}/preview/url", json={"url": URL}, headers=headers)
        error(response, 401, "invalid_session")
    preview = api.preview(URL)
    assert api.call("DELETE", "/sessions/current").status_code == 204
    error(api.start(preview), 401, "invalid_session")


def test_session_token_is_stored_only_as_a_hash(api, app):
    service = app.state.lifecycle
    assert service.repository.find_session(api.token, service.clock()) is None
    assert service.authenticate(api.token)


def test_mixed_codes(api):
    response = api.upload(qr_png("upi://pay?pa=someone@bank", "https://bit.ly/qr-demo"))
    payment, web = response.json()["candidates"]
    assert (payment["type"], payment["selectable"]) == ("payment", False)
    assert (web["type"], web["selectable"]) == ("web_url", True)
    assert "someone" not in response.text
    error(api.start(response.json(), candidate=0), 422, "candidate_not_selectable")
    assert api.start(response.json(), candidate=1).status_code == 202


def test_image_errors(api):
    error(api.upload(b"not an image"), 415, "unsupported_type")
    error(api.upload(qr_png(URL), "image/jpeg"), 415, "type_mismatch")
    error(api.upload(b"\x89PNG\r\n\x1a\n" + b"0" * 50), 422, "corrupt_image")
    error(api.upload(qr_png(URL), data={"url": URL}), 422, "conflicting_input")
    files = [("file", ("a", qr_png(URL))), ("file", ("b", qr_png(URL)))]
    error(api.call("POST", "/preview/image", files=files), 422, "conflicting_input")
    error(api.call("POST", "/preview/image", files=files * 2), 422, "invalid_request")
    error(api.call("POST", "/preview/image", json={}), 415, "unsupported_type")
    error(api.call("POST", "/preview/image", files={"other": ("a", b"x")}), 422, "missing_file")


@pytest.mark.parametrize("kind", ["PNG", "JPEG", "WEBP"])
def test_the_largest_image_stays_in_memory(api, policy, monkeypatch, kind):
    """IN-02, PR-04. A temporary file would persist raw QR bytes, so none can be created here."""
    monkeypatch.setattr(tempfile, "tempdir", "/nonexistent")
    limit, declared = policy.limits.image_max_bytes, f"image/{kind.lower()}"
    assert limit == 10_485_760
    picture = image_bytes(qr_pixels(URL), kind)
    assert api.upload(grown(picture, limit), declared).status_code == 200
    error(api.upload(grown(picture, limit + 1), declared), 413, "file_too_large")
    error(api.upload(grown(picture, limit + 200_000), declared), 413, "body_too_large")


@pytest.mark.parametrize("readable", [True, False])
def test_image_bytes_are_gone_after_the_answer(api, policy, readable):
    """PR-04. Success and failure alike."""
    picture = qr_png(URL) if readable else image_bytes(np.full((50, 50), 255, np.uint8))
    image = grown(picture, policy.limits.image_max_bytes)
    api.upload(picture)  # whatever is loaded once is loaded now
    tracemalloc.start()
    try:
        before = tracemalloc.get_traced_memory()[0]
        assert api.upload(image).status_code == (200 if readable else 422)
        gc.collect()
        left, most = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert most - before > len(image)
    assert left - before < 200_000


def test_url_errors_do_not_echo_the_input(api):
    secret = "hunter2"
    body = {"url": f"https://me:{secret}@example.com"}
    response = api.call("POST", "/preview/url", json=body)
    assert error(response, 422, "embedded_credentials")["field"] == "url"
    assert secret not in response.text
    error(api.call("POST", "/preview/url", json={"url": "tel:123"}), 422, "unsupported_scheme")
    error(
        api.call("POST", "/preview/url", json={"url": URL, "file": secret}), 422, "invalid_request"
    )
    error(api.call("POST", "/preview/url", content=b"{"), 422, "invalid_request")
    error(api.call("POST", "/preview/url", json={"url": "x" * 70_000}), 413, "body_too_large")
    error(api.call("GET", "/nope"), 404, "not_found")


def test_failed_preview_keeps_the_previous_scan_and_a_new_one_clears_it(api):
    first = api.start(api.preview(URL)).json()["investigation_id"]
    api.upload(b"broken")
    assert api.call("GET", f"/investigations/{first}").status_code == 200
    api.preview(URL)
    error(api.call("GET", f"/investigations/{first}"), 404, "not_found")


def test_duplicate_starts(api, held):
    preview = api.preview(URL)
    first = api.start(preview)
    assert api.start(preview).json() == first.json()
    error(api.start(preview, allow=lambda o: False), 409, "idempotency_conflict")
    error(api.start(preview, key="another-key"), 409, "investigation_active")


def test_concurrent_starts_create_one_investigation(api, held):
    service = held.state.lifecycle
    session = service.authenticate(api.token)
    preview = service.preview_url(session, URL)
    request = StartInvestigationRequest(
        preview_id=preview.preview_id, candidate_id="cnd-01", idempotency_key="same-key-1"
    )
    with ThreadPoolExecutor(8) as pool:
        records = list(pool.map(lambda _: service.start(session, request), range(24)))
    assert len({r.investigation_id for r in records}) == 1


def test_worker_replay_changes_nothing(api, app):
    investigation_id = api.start(api.preview(URL)).json()["investigation_id"]
    before = api.call("GET", f"/investigations/{investigation_id}/report").json()
    assert app.state.worker.run(investigation_id) is False
    assert api.call("GET", f"/investigations/{investigation_id}/report").json() == before


def test_other_sessions_see_nothing(api):
    preview = api.preview(URL)
    investigation_id = api.start(preview).json()["investigation_id"]
    other = Api(api.client)
    path = f"/investigations/{investigation_id}"
    for method, suffix in [("GET", ""), ("GET", "/report"), ("POST", "/cancel"), ("DELETE", "")]:
        error(other.call(method, path + suffix), 404, "not_found")
    error(other.start(preview), 404, "not_found")


def test_new_site_pauses_until_consent(api):
    investigation_id = api.start(api.preview("https://bit.ly/qr-demo")).json()["investigation_id"]
    state = api.status(investigation_id)
    assert state["status"] == "awaiting_consent"
    assert {o["target_scope"] for o in state["pending_consent"]["options"]} == {"example.org"}
    contacted = {a["target_id"] for a in state["timeline"] if a["check"] != "local_inspection"}
    masked = {t["target_id"]: t["masked"] for t in state["targets"]}
    assert not any("example.org" in masked.get(i, "") for i in contacted)
    error(api.call("GET", f"/investigations/{investigation_id}/report"), 409, "report_not_ready")

    error(api.answer(state | {"revision": state["revision"] - 1}), 409, "stale_revision")
    path = f"/investigations/{investigation_id}/consent"
    forged = {
        "request_id": state["pending_consent"]["request_id"],
        "revision": state["revision"],
        "decisions": [{"disclosure_id": "dsc-forged", "decision": "allow"}],
    }
    error(api.call("POST", path, json=forged), 422, "unknown_disclosure")
    assert api.answer(state).status_code == 200
    assert api.status(investigation_id)["status"] == "completed"
    error(api.answer(state), 409, "no_pending_consent")


def test_paused_scan_expires_at_the_original_deadline(api, clock):
    investigation_id = api.start(api.preview("https://bit.ly/qr-demo")).json()["investigation_id"]
    paused = api.status(investigation_id)
    clock.advance(seconds=90)
    error(api.answer(paused), 409, "no_pending_consent")
    state = api.status(investigation_id)
    assert (state["status"], state["stop_reason"]) == ("completed", "deadline_exceeded")
    report = api.call("GET", f"/investigations/{investigation_id}/report").json()
    assert report["coverage"]["status"] == "Partial"
    assert len(report["redirects"]) == 1


def test_cancel_keeps_finished_checks(api):
    investigation_id = api.start(api.preview("https://bit.ly/qr-demo")).json()["investigation_id"]
    path = f"/investigations/{investigation_id}"
    assert api.call("POST", f"{path}/cancel").json()["status"] == "cancelled"
    assert api.call("POST", f"{path}/cancel").json()["status"] == "cancelled"
    report = api.call("GET", f"{path}/report").json()
    assert report["interrupted"] and report["evidence"]


def test_cancel_after_completion_is_refused(api):
    investigation_id = api.start(api.preview(URL)).json()["investigation_id"]
    error(api.call("POST", f"/investigations/{investigation_id}/cancel"), 409, "already_finished")


@pytest.mark.parametrize("ending", ["cancel", "clear", "end_session"])
def test_late_worker_writes_are_dropped(api, held, ending):
    """The user ends the scan while a tool is running."""
    investigation_id = api.start(api.preview(URL)).json()["investigation_id"]
    path = f"/investigations/{investigation_id}"
    tool = held.state.lifecycle.registry.all()[0]
    original = tool.run

    def interrupted(target, context):
        method, where = {
            "cancel": ("POST", f"{path}/cancel"),
            "clear": ("DELETE", path),
            "end_session": ("DELETE", "/sessions/current"),
        }[ending]
        assert api.call(method, where).status_code in (200, 204)
        return original(target, context)

    tool.run = interrupted
    assert held.state.worker.run(investigation_id) is False
    if ending == "cancel":
        state = api.status(investigation_id)
        assert state["status"] == "cancelled"
        assert "completed" not in {
            a["status"] for a in state["timeline"] if a["check"] == "dns_resolution"
        }
    else:
        with pytest.raises(RecordGone):
            held.state.lifecycle.repository.get_investigation(investigation_id)


def test_inactivity_deletes_everything(api, app, clock):
    """FRD section 10. The page reads the status on its own, so only an action is activity."""
    investigation_id = api.start(api.preview(URL)).json()["investigation_id"]
    clock.advance(minutes=29)
    error(api.call("POST", "/preview/url", json={"url": "typo"}), 422, "missing_scheme")
    clock.advance(minutes=29)
    assert api.status(investigation_id)["report_available"]
    clock.advance(minutes=1)
    error(api.call("GET", f"/investigations/{investigation_id}"), 401, "invalid_session")
    with pytest.raises(RecordGone):
        app.state.lifecycle.repository.get_investigation(investigation_id)


def test_secrets_stay_out_of_responses_and_logs(api, caplog):
    caplog.set_level("DEBUG")
    url = "https://www.example.com/reset/opensesame?token=s3cr3tvalue&next=https://a.example/x9"
    report = api.investigate(url)
    everything = str(report) + caplog.text
    for secret in ("opensesame", "s3cr3tvalue", "x9"):
        assert secret not in everything
    assert "www.example.com" not in "".join(
        r.getMessage() for r in caplog.records if r.name.startswith("app")
    )
    assert report["evidence"][0]["value"]["nested_urls"][0]["nested_host"] == "a.example"


def test_unlisted_grants_are_denials(api):
    preview = api.preview(URL)
    options = preview["candidates"][0]["disclosures"]
    body = {
        "preview_id": preview["preview_id"],
        "candidate_id": "cnd-01",
        "idempotency_key": "key-00000001",
        "grants": decisions(options[:1], lambda o: True),
    }
    investigation_id = api.call("POST", "/investigations", json=body).json()["investigation_id"]
    report = api.call("GET", f"/investigations/{investigation_id}/report").json()
    assert [c["decision"] for c in report["consents"]].count("deny") == len(options) - 1


def test_responses_are_private(api):
    response = api.client.get(f"{PREFIX}/health")
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-request-id"].startswith("req-")


def test_storage_outage_uses_the_error_envelope(api, app, monkeypatch):
    def down(*_):
        raise StorageUnavailable("OperationalError")

    monkeypatch.setattr(app.state.lifecycle.repository, "find_session", down)
    body = error(api.call("POST", "/preview/url", json={"url": URL}), 503, "unavailable")
    assert body["retryable"]


def test_identifiers_with_nul_match_nothing(api):
    error(api.call("GET", "/investigations/inv%00"), 404, "not_found")
    preview = api.preview(URL) | {"preview_id": "prv\0"}
    error(api.start(preview), 404, "not_found")
