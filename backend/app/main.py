from fastapi import FastAPI

from app.contracts.health import HealthResponse

app = FastAPI(title="QRShield", version="0.1.0")


@app.get("/api/v1/health", response_model=HealthResponse)
def health() -> HealthResponse:
    return HealthResponse(
        status="unavailable",
        service="qrshield-backend",
        version="0.1.0",
        investigation_ready=False,
    )
