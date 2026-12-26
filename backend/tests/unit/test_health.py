from fastapi.testclient import TestClient

from app.main import app


def test_health_reports_foundation_without_investigation_capabilities():
    with TestClient(app) as client:
        response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json"
    assert response.json() == {
        "status": "unavailable",
        "service": "qrshield-backend",
        "version": "0.1.0",
        "investigation_ready": False,
    }
