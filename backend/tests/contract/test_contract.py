"""P3-06: the published interface, its examples and its guide describe this code."""

import ast
import hashlib
import json
import re
import tomllib

from packaging.version import Version

from app.config import Settings
from app.contracts.reports import Report
from app.main import VERSION
from scripts.export_contract import BACKEND, DOCS, build

SCHEMA = json.loads((DOCS / "openapi.json").read_text(encoding="utf-8"))
GUIDE = (DOCS / "README.md").read_text(encoding="utf-8")
OPERATIONS = [
    (method.upper(), path, operation)
    for path, operations in SCHEMA["paths"].items()
    for method, operation in operations.items()
]


def is_route(path: str, template: str) -> bool:
    return bool(re.fullmatch(re.sub(r"\{\w+\}", "[^/]+", template), path))


def test_committed_schema_and_examples_are_current():
    files = build()
    for name, text in files.items():
        assert (DOCS / name).read_text(encoding="utf-8") == text, f"{name} is out of date"
    examples = {f"examples/{path.name}" for path in (DOCS / "examples").glob("*.json")}
    assert examples == files.keys() - {"openapi.json"}


def test_the_interface_is_the_reviewed_one():
    interface = json.dumps([SCHEMA["paths"], SCHEMA["components"]], sort_keys=True)
    fingerprint = hashlib.sha256(interface.encode()).hexdigest()
    assert fingerprint in GUIDE, (
        f"v1 is frozen and this changes it. After the review by A and B, enter {fingerprint}"
    )


def test_there_is_an_example_of_every_answer():
    """500 and 503 look like the other errors and need a fault. 204 has no content."""
    shown = [
        json.loads(path.read_text(encoding="utf-8")) for path in (DOCS / "examples").glob("*.json")
    ]
    statuses = {str(example["response"]["status"]) for example in shown}
    assert statuses == {s for _, _, o in OPERATIONS for s in o["responses"]} - {"204", "500", "503"}
    for method, template, operation in OPERATIONS:
        success = min(operation["responses"])
        assert success == "204" or any(
            (example["request"]["method"], str(example["response"]["status"])) == (method, success)
            and is_route(example["request"]["path"], template)
            for example in shown
        ), f"{method} {template} has no example"


def test_example_reports_match_the_contract_and_show_every_verdict():
    verdicts = set()
    for path in (DOCS / "examples").glob("report-*.json"):
        body = json.loads(path.read_text(encoding="utf-8"))["response"]["body"]
        verdicts.add(Report.model_validate(body).verdict.verdict.value)
    assert verdicts == {
        "High risk", "Suspicious", "Inconclusive", "No strong warning observed",
    }  # fmt: skip


def test_errors_use_one_documented_shape():
    assert "HTTPValidationError" not in SCHEMA["components"]["schemas"]
    for _, _, operation in OPERATIONS:
        for status, response in operation["responses"].items():
            if int(status) >= 400:
                reference = response["content"]["application/json"]["schema"]["$ref"]
                assert reference.endswith("/ErrorResponse")


def test_the_guide_lists_every_error_code_with_its_status():
    statuses = {"ApiError": None, "ImageRejected": 422, "UrlRejected": 422}  # None: always given
    raised = {(405, "method_not_allowed")}  # comes from the framework
    for file in (BACKEND / "app").rglob("*.py"):
        for call in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
            if isinstance(call, ast.Call) and getattr(call.func, "id", None) in statuses:
                given = [a.value for a in call.args if isinstance(a, ast.Constant)]
                numbers = [v for v in given if isinstance(v, int)]
                codes = [v for v in given if isinstance(v, str) and re.fullmatch(r"[a-z_]+", v)]
                status = numbers[0] if numbers else statuses[call.func.id]
                raised |= {(status, code) for code in codes}
    raised.remove((422, "missing_location"))  # about a redirect during a scan, never an answer
    rows = re.findall(r"^\| (\d{3}) \| `(\w+)` \|", GUIDE, re.MULTILINE)
    assert {(int(status), code) for status, code in rows} == raised
    assert len(rows) == len(raised)


def test_private_fields_are_not_in_the_public_schema():
    private = {"Target", "InvestigationRecord", "PreviewRecord", "SessionRecord"}
    assert not private & set(SCHEMA["components"]["schemas"])


def test_the_candidate_has_one_version():
    project = tomllib.loads((BACKEND / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    version = Version(VERSION)
    assert version == Version(project["version"])
    assert f"`{VERSION}`" in GUIDE
    assert Settings.http_user_agent == f"QRShield/{version.major}.{version.minor}"


def test_the_acceptance_matrix_names_real_tests():
    repository = DOCS.parents[1]
    text = (repository / "docs" / "acceptance-matrix.md").read_text(encoding="utf-8")
    scenarios = text.partition("## Integrated review")[0]
    assert re.findall(r"^\| ([A-W]) \|", scenarios, re.MULTILINE) == list("ABCDEFGHIJKLMNOPQRSTUVW")
    for file, name in re.findall(r"`([\w./-]+\.(?:py|ts))::([^`]+)`", text):
        folder = repository if file.startswith("frontend/") else repository / "backend" / "tests"
        test = f"def {name}(" if file.endswith(".py") else f'test("{name}"'
        assert test in (folder / file).read_text(encoding="utf-8"), f"{file} has no test {name}"
