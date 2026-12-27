"""FRD acceptance scenarios with simulated external evidence.

Scenario letters follow FRD sections 7, 9 and 11. docs/acceptance-matrix.md lists the tests for
every letter, here and elsewhere.
"""

import pytest
from fastapi.testclient import TestClient

from app.engine.report import build_report
from tests.helpers import Api, qr_png, rule

BASE = "https://www.example.com"


def test_a_direct_address_without_signals(api):
    report = api.investigate(f"{BASE}/")
    assert report["verdict"]["verdict"] == "No strong warning observed"
    assert "Safety remains unverified" in report["verdict"]["guidance"]
    assert report["score"] == {"raw": 0, "capped": 0}
    assert report["coverage"]["status"] == "Complete"
    assert report["final"]["registrable_domain"] == "example.com"
    assert report["contains_simulated_evidence"]


def test_shared_example_from_a_qr_image(api):
    preview = api.upload(qr_png("https://bit.ly/qr-demo")).json()
    investigation_id = api.start(preview).json()["investigation_id"]
    api.answer(api.status(investigation_id))
    report = api.call("GET", f"/investigations/{investigation_id}/report").json()
    assert report["verdict"]["verdict"] == "Suspicious"
    assert "not independently confirmed" in report["verdict"]["reason"]
    assert report["score"] == {"raw": 35, "capped": 35}
    assert report["coverage"]["status"] == "Complete"
    assert rule(report, "R-08")["status"] == "not_assessed"
    assert [f["rule_id"] for f in report["findings"][:2]] == ["R-14", "R-07"]
    linked = [e["rule_contributions"] for e in report["evidence"] if e["rule_contributions"]]
    assert linked == [{"R-07": 10}, {"R-14": 25}]


def test_b_short_link_with_two_independent_detections(api):
    report = api.investigate("https://bit.ly/confirmed")
    assert report["verdict"]["verdict"] == "High risk"
    assert report["score"]["raw"] < 60
    assert report["findings"][0]["kind"] == "corroborated_detection"
    assert report["redirects"][0]["destination"]["registrable_domain"] == "example.net"


def test_c_redirect_loop(api):
    report = api.investigate(f"{BASE}/loop-a")
    assert "loop" in report["resolution"]
    assert len(report["redirects"]) == 2
    assert report["final"] is None and report["last_confirmed"]
    assert (report["coverage"]["status"], report["verdict"]["verdict"]) == (
        "Partial",
        "Inconclusive",
    )


@pytest.mark.parametrize("path", ["fallback", "quota", "stale"])
def test_e_s_t_another_source_restores_coverage(api, path):
    report = api.investigate(f"{BASE}/{path}")
    assert report["coverage"]["status"] == "Complete"
    assert report["verdict"]["verdict"] == "No strong warning observed"
    kinds = {f["kind"] for f in report["findings"]}
    expected = "historical_detection" if path == "stale" else "source_unavailable"
    assert expected in kinds


def test_f_declined_exact_url(api):
    report = api.investigate(f"{BASE}/", allow=lambda o: o["check"] != "reputation")
    assert (report["coverage"]["status"], report["verdict"]["verdict"]) == (
        "Partial",
        "Inconclusive",
    )
    assert {m["status"] for m in report["missing_checks"]} == {"declined"}
    assert rule(report, "R-08")["status"] == "not_matched"  # the domain lookup still ran


def test_declining_everything_keeps_local_findings(api):
    report = api.investigate("http://www.example.com/paypal", allow=lambda o: False)
    assert report["score"]["raw"] == 30
    assert report["verdict"]["verdict"] == "Suspicious"
    assert report["coverage"]["status"] == "Partial"
    assert not report["contains_simulated_evidence"]
    assert {m["check"] for m in report["missing_checks"]} == {
        "dns_resolution",
        "destination_contact",
        "registration",
        "reputation",
    }


def test_production_mode_has_no_simulated_evidence(plain_api):
    report = plain_api.investigate("https://bit.ly/qr-demo")
    assert not report["contains_simulated_evidence"]
    assert report["verdict"]["verdict"] == "Inconclusive"
    assert report["score"]["raw"] == 10


def test_j_invalid_certificate_is_not_bypassed(api):
    report = api.investigate("http://www.example.com/upgrade")
    assert rule(report, "R-11")["contribution"] == 10
    assert rule(report, "R-13")["contribution"] == 15
    assert report["final"] is None


def test_m_conflicting_sources_stay_visible(api):
    report = api.investigate("https://www.example.org/conflict")
    assert report["verdict"]["verdict"] == "Suspicious"
    results = [e["value"]["result"] for e in report["evidence"] if e["check"] == "reputation"]
    assert results == ["detection", "no_match"]
    question = next(q for q in report["questions"] if q["question_id"] == "corroboration")
    assert "disagree" in question["reason"]


@pytest.mark.parametrize(
    ("path", "state"),
    [("forbidden", "refused"), ("missing", "not_found"), ("broken", "server_error")],
)
def test_q_error_responses_confirm_the_destination(api, path, state):
    report = api.investigate(f"{BASE}/{path}")
    assert report["accessibility"]["state"] == state
    assert report["final"] and report["coverage"]["status"] == "Complete"


@pytest.mark.parametrize("path", ["to-private", "to-literal"])
def test_q_private_redirects_are_never_contacted(api, path):
    report = api.investigate(f"{BASE}/{path}")
    assert report["policy_blocks"]
    assert report["final"] is None
    blocked = report["redirects"][0]["destination"]["target_id"]
    assert not any(
        e["target_id"] == blocked and e["check"] == "destination_contact" and e["value"]
        for e in report["evidence"]
    )


@pytest.mark.parametrize("path", ["no-location", "to-script"])
def test_redirect_without_a_usable_address(api, path):
    report = api.investigate(f"{BASE}/{path}")
    assert "without a usable" in report["resolution"]
    assert report["final"] is None and report["last_confirmed"]


def test_redirects_stop_after_ten(api):
    report = api.investigate(f"{BASE}/hop/0")
    assert len(report["redirects"]) == 10
    assert report["final"] is None
    assert rule(report, "R-12")["status"] == "matched"


def test_o_denying_a_new_site_skips_only_that_site(api):
    report = api.investigate(
        "https://bit.ly/qr-demo", allow=lambda o: o["target_scope"] != "example.org"
    )
    assert report["final"] is None
    assert len(report["redirects"]) == 1
    assert "You declined" in str(report["missing_checks"])


def test_w_an_update_changes_only_later_scans(app, policy):
    """AD-01, RP-01. The new policy also names a look-alike list that is not installed yet."""
    url = "https://bit.ly/qr-demo"
    finished, paused, later = (Api(TestClient(app)) for _ in range(3))
    before = finished.investigate(url)
    state = paused.status(paused.start(paused.preview(url)).json()["investigation_id"])
    assert state["status"] == "awaiting_consent"

    shortener = policy.rules["R-07"].model_copy(update={"points": 60})
    lookalikes = policy.references.confusables.model_copy(
        update={"version": "18.0.0", "sha256": "0" * 64}
    )
    files = policy.references.model_copy(update={"confusables": lookalikes})
    app.state.lifecycle.policy = policy.model_copy(
        update={
            "version": "P1.2",
            "rules": policy.rules | {"R-07": shortener},
            "references": files,
        }
    )
    assert paused.answer(state).status_code == 200

    def outcome(report):
        used = report["policy_version"], report["reference_versions"]["confusables"]
        return *used, report["score"]["raw"], rule(report, "R-15")["status"]

    during = paused.call("GET", f"/investigations/{state['investigation_id']}/report").json()
    assert outcome(before) == outcome(during) == ("P1.1", "17.0.0", 35, "not_matched")
    assert outcome(later.investigate(url)) == ("P1.2", "18.0.0", 85, "not_assessed")
    path = f"/investigations/{before['investigation_id']}/report"
    assert finished.call("GET", path).json() == before


@pytest.mark.parametrize(
    "url",
    ["https://bit.ly/qr-demo", "https://bit.ly/confirmed", f"{BASE}/loop-a", f"{BASE}/bad-cert",
     f"{BASE}/stale", f"{BASE}/quota"],
)  # fmt: skip
def test_a_report_can_be_computed_again_from_what_was_stored(app, url):
    """RP-01, AD-01. The record holds the evidence, the time and the policy. Nothing else counts."""
    shown = Api(TestClient(app)).investigate(url)
    record = app.state.lifecycle.repository.get_investigation(shown["investigation_id"])
    stored, record.report = record.report, None
    assert stored.model_dump(mode="json") == shown
    assert build_report(record, stored.analysis_time, stored.stop_reason) == stored
