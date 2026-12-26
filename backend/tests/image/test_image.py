"""The packaged image, run the way AWS Lambda runs it: through the emulator inside the image.

Needs Docker and an image built from this working tree. From backend/:
    docker build --platform linux/amd64 --provenance=false -t qrshield-backend:test .
    TEST_IMAGE=qrshield-backend:test uv run pytest tests/image

Checks are simulated, the database is a throwaway container, and nothing reaches AWS.
"""

import hashlib
import json
import os
import re
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path
from uuid import uuid4

import httpx2
import pytest
import trustme

from tests.conftest import SCENARIO
from tests.helpers import Api, FunctionUrl, grown, image_bytes, qr_pixels, qr_png

IMAGE = os.environ.get("TEST_IMAGE", "")
pytestmark = pytest.mark.skipif(not IMAGE, reason="TEST_IMAGE is not set")

BACKEND = Path(__file__).parents[2]
SCHEMA = BACKEND.parent / "infra" / "database" / "schema.sql"
PASSWORD = "only-for-this-test"
FUNCTIONS = ("api", "worker", "maintenance")
TLS = """cp /tls/server.key /tls/server.pem "$PGDATA"/ && chmod 600 "$PGDATA/server.key"
printf "ssl=on\\nssl_cert_file='server.pem'\\nssl_key_file='server.key'\\n" \
  >> "$PGDATA/postgresql.conf"
"""


@pytest.fixture(autouse=True)
def network_calls():
    """Unlike every other test, these talk to containers on this machine."""


def docker(*arguments: str) -> str:
    done = subprocess.run(["docker", *arguments], capture_output=True, text=True)  # noqa: S603, S607
    assert done.returncode == 0, done.stderr
    return (done.stdout + done.stderr).strip()


def until(check, seconds: float = 20):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            if result := check():
                return result
        except (AssertionError, OSError):
            pass
        time.sleep(0.2)
    raise AssertionError("not ready in time")


class Containers:
    def __init__(self) -> None:
        self.prefix = f"qrshield-{uuid4().hex[:8]}"
        docker("network", "create", self.prefix)
        self.names: list[str] = []

    def start(self, name: str, *arguments: str, files: tuple[tuple[Path, str], ...] = ()) -> None:
        full = f"{self.prefix}-{name}"
        docker("create", "--name", full, "--network", self.prefix, "--network-alias", name,
               *arguments)  # fmt: skip
        self.names.append(full)
        for source, target in files:
            docker("cp", str(source), f"{full}:{target}")
        docker("start", full)

    def function(self, name: str, **environment: str):
        """One Lambda function. As on AWS, everything outside /tmp is read-only."""
        values = {
            "AWS_REGION": "eu-central-1",
            "AWS_ACCESS_KEY_ID": "test",
            "AWS_SECRET_ACCESS_KEY": "test",
            "AWS_LAMBDA_LOG_FORMAT": "JSON",
            "AWS_LAMBDA_LOG_LEVEL": "INFO",
            "STORAGE_BACKEND": "postgres",
            "DATABASE_URL": f"postgresql://qrshield_backend:{PASSWORD}@db/postgres",
            "WORKER_MODE": "lambda",
            # The emulator serves every function under this name.
            "WORKER_FUNCTION_NAME": "function",
            "AWS_ENDPOINT_URL_LAMBDA": "http://worker:8080",
        } | environment
        settings = [part for item in values.items() for part in ("-e", "=".join(item))]
        self.start(name, "--read-only", "--tmpfs", "/tmp", "-p", "127.0.0.1::8080",  # noqa: S108
                   "-v", f"{SCENARIO}:/demo.json:ro", *settings, IMAGE,
                   f"app.handlers.{name}.handler")  # fmt: skip
        container = self.names[-1]

        def invoke(event, context=None) -> dict:
            address = docker("port", container, "8080")  # a new one after every start
            url = f"http://{address}/2015-03-31/functions/function/invocations"
            request = urllib.request.Request(url, json.dumps(event).encode())  # noqa: S310
            try:
                with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310
                    return json.load(response)
            except urllib.error.HTTPError as failed:  # the emulator's answer to a failed start
                return json.load(failed)

        until(lambda: "exec '/var/runtime/bootstrap'" in self.logs(name))
        return invoke

    def logs(self, name: str) -> str:
        return docker("logs", f"{self.prefix}-{name}")

    def sql(self, statement: str) -> str:
        return docker("exec", f"{self.prefix}-db", "psql", "-U", "postgres", "-tAc", statement)

    def remove(self) -> None:
        for name in self.names:
            docker("rm", "-f", "-v", name)
        docker("network", "rm", self.prefix)


@pytest.fixture(scope="module")
def containers():
    running = Containers()
    yield running
    running.remove()


@pytest.fixture(scope="module")
def deployed(containers, tmp_path_factory):
    """PostgreSQL with TLS, and the three functions with simulated checks."""
    files = tmp_path_factory.mktemp("tls")
    certificate = trustme.CA().issue_cert("db")
    certificate.private_key_pem.write_to_path(files / "server.key")
    certificate.cert_chain_pems[0].write_to_path(files / "server.pem")
    files.chmod(0o755)  # the copy keeps this mode, and another user reads it
    for file in files.iterdir():
        file.chmod(0o644)
    (files / "2.sql").write_text(f"alter role qrshield_backend password '{PASSWORD}'")
    (files / "3.sh").write_text(TLS)
    prepare = "/docker-entrypoint-initdb.d"
    containers.start(
        "db", "-e", f"POSTGRES_PASSWORD={PASSWORD}", "postgres:17-alpine",
        files=(
            (files, "/tls"),
            (SCHEMA, f"{prepare}/1.sql"),
            (files / "2.sql", f"{prepare}/2.sql"),
            (files / "3.sh", f"{prepare}/3.sh"),
        ),
    )  # fmt: skip
    simulated = {"APP_ENV": "test", "FIXTURE_SCENARIO": "/demo.json"}
    functions = {name: containers.function(name, **simulated) for name in FUNCTIONS}
    database = f"{containers.prefix}-db"
    until(lambda: docker("exec", database, "pg_isready", "-h", "127.0.0.1", "-U", "postgres"))
    # The first call loads the code. On AWS that happens before the event is delivered.
    assert functions["worker"]({"investigation_id": "inv-none"}) == {"ran": False}
    return functions


@pytest.fixture
def api(deployed):
    return Api(FunctionUrl(deployed["api"]))


def test_the_image_holds_this_code_and_nothing_private():
    listing = """import hashlib, json, pathlib
root = pathlib.Path("/var/task/app")
print(json.dumps({str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
    for p in root.rglob("*") if p.is_file() and p.suffix != ".pyc"}))"""
    packaged = json.loads(docker("run", "--rm", "--entrypoint", "python", IMAGE, "-c", listing))
    app = BACKEND / "app"
    assert packaged == {
        str(p.relative_to(app)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in app.rglob("*")
        if p.is_file() and p.suffix != ".pyc"
    }
    top = docker("run", "--rm", "--entrypoint", "ls", IMAGE, "-A", "/var/task").split()
    assert not {".env", ".env.example", "tests", "scripts"} & set(top)
    settings = json.loads(docker("image", "inspect", IMAGE))[0]["Config"]["Env"]
    assert "APP_ENV=production" in settings
    assert not [s for s in settings if re.search("KEY|SECRET|TOKEN|PASSWORD|DATABASE", s)]


@pytest.mark.parametrize("name", FUNCTIONS)
def test_simulated_checks_cannot_run_in_production(containers, name):
    function = containers.function(name, APP_ENV="production", FIXTURE_SCENARIO="/demo.json")
    answer = function({})
    assert answer["errorMessage"] == "FIXTURE_SCENARIO must not be set in production"
    docker("rm", "-f", containers.names.pop())


def test_the_largest_image_passes_through_a_container_that_cannot_write(containers):
    """IN-02, PR-04. The same image as an ordinary web server. AWS Lambda refuses such a request."""
    containers.start("web", "--read-only", "-p", "127.0.0.1::8000", "-e", "APP_ENV=test",
                     "--entrypoint", "python", IMAGE, "-m", "uvicorn", "app.main:create_app",
                     "--factory", "--host", "0.0.0.0")  # fmt: skip  # noqa: S104
    container = containers.names[-1]
    with pytest.raises(AssertionError, match="No usable temporary directory"):
        docker("exec", container, "python", "-c", "import tempfile; tempfile.TemporaryFile()")
    address = f"http://{docker('port', container, '8000')}"
    until(lambda: urllib.request.urlopen(f"{address}/api/v1/health", timeout=5))  # noqa: S310
    with httpx2.Client(base_url=address, timeout=30) as client:
        api = Api(client)
        for kind in ("PNG", "JPEG", "WEBP"):
            picture = image_bytes(qr_pixels("https://bit.ly/qr-demo"), kind)
            for size, status in ((10_485_760, 200), (10_485_761, 413)):
                answer = api.upload(grown(picture, size), f"image/{kind.lower()}")
                assert answer.status_code == status, (kind, size, answer.text)


def test_an_uploaded_code_is_investigated_by_the_worker_function(api, containers):
    preview = api.upload(qr_png("https://bit.ly/qr-demo")).json()
    begun = time.monotonic()
    first = api.start(preview)
    assert first.status_code == 202 and time.monotonic() - begun < 10
    scan = first.json()["investigation_id"]
    state = until(lambda: (s := api.status(scan))["status"] == "awaiting_consent" and s)
    assert api.answer(state).status_code == 200
    until(lambda: api.status(scan)["status"] == "completed")
    report = api.call("GET", f"/investigations/{scan}/report").json()
    assert report["verdict"]["verdict"] == "Suspicious" and report["score"]["capped"] == 35
    assert report["coverage"]["status"] == "Complete"
    assert "SSL" in containers.sql("select 'SSL' from pg_stat_ssl where ssl limit 1")


def test_a_lost_event_is_made_up_for_and_expired_data_goes(api, deployed, containers):
    preview, worker = api.preview("https://www.example.com/"), f"{containers.prefix}-worker"
    docker("stop", "-t", "0", worker)
    response = api.start(preview)
    assert response.status_code == 202
    scan = response.json()["investigation_id"]
    assert api.status(scan)["status"] == "queued"
    docker("start", worker)
    until(lambda: deployed["worker"]({"investigation_id": "inv-none"}) == {"ran": False})
    # Pretend that the start was a while ago, so that nobody can still be on the way.
    containers.sql("update qrshield.work_claims set ready_at = ready_at - interval '20 seconds'")
    assert deployed["maintenance"]({}) == {"expired": 0, "finished": 0, "restarted": 1}
    until(lambda: api.status(scan)["status"] == "completed")
    assert deployed["worker"]({"investigation_id": scan}) == {"ran": False}

    containers.sql("update qrshield.sessions set expires_at = now()")
    assert deployed["maintenance"]({})["expired"] >= 1
    assert containers.sql("select count(*) from qrshield.investigations") == "0"
    assert api.call("GET", f"/investigations/{scan}").status_code == 401


def test_logs_hold_codes_but_no_addresses_or_secrets(api, containers):
    logs = {name: containers.logs(name) for name in FUNCTIONS}
    for name, text in logs.items():
        for private in ("bit.ly", "example.", "scholarship", PASSWORD, api.token):
            assert private not in text, (name, private)
    lines = [json.loads(line) for line in logs["worker"].splitlines() if line.startswith("{")]
    events = [line for line in lines if line["message"].startswith("event ")]
    assert {"completed"} <= {e["outcome"] for e in events}
    assert all(isinstance(e.get("duration_ms", 0), int) for e in events)
    assert any(e.get("code") == "all_questions_resolved" for e in events)
