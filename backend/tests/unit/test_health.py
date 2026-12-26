from fastapi.testclient import TestClient

from app.config import Settings
from app.main import VERSION, create_app


def test_health_reports_service_identity_and_missing_providers():
    with TestClient(create_app(Settings())) as client:
        response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json"
    health = response.json()
    assert health["status"] == "degraded"
    assert health["service"] == "qrshield-backend"
    assert health["version"] == VERSION
    assert health["investigation_ready"] is True
    assert health["fixture_mode"] is False
    states = {c["name"]: c["state"] for c in health["capabilities"]}
    assert states["report_generation"] == "available"
    assert "unavailable" in states.values()
