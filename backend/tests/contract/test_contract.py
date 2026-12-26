import json
import re

from app.contracts.reports import Report
from scripts.export_contract import DOCS, build


def test_committed_schema_and_examples_are_current():
    for name, text in build().items():
        assert (DOCS / name).read_text(encoding="utf-8") == text, f"{name} is out of date"


def test_example_reports_match_the_contract_and_show_every_verdict():
    verdicts = set()
    for path in (DOCS / "examples").glob("report-*.json"):
        body = json.loads(path.read_text(encoding="utf-8"))["response"]["body"]
        verdicts.add(Report.model_validate(body).verdict.verdict.value)
    assert verdicts == {
        "High risk", "Suspicious", "Inconclusive", "No strong warning observed",
    }  # fmt: skip


def test_errors_use_one_documented_shape():
    schema = json.loads((DOCS / "openapi.json").read_text(encoding="utf-8"))
    assert "HTTPValidationError" not in schema["components"]["schemas"]
    for operations in schema["paths"].values():
        for operation in operations.values():
            for status, response in operation["responses"].items():
                if int(status) >= 400:
                    reference = response["content"]["application/json"]["schema"]["$ref"]
                    assert reference.endswith("/ErrorResponse")


def test_private_fields_are_not_in_the_public_schema():
    schemas = json.loads((DOCS / "openapi.json").read_text(encoding="utf-8"))["components"][
        "schemas"
    ]
    assert not {"Target", "InvestigationRecord", "PreviewRecord", "SessionRecord"} & set(schemas)


def test_the_acceptance_matrix_names_real_tests():
    repository = DOCS.parents[1]
    text = (repository / "docs" / "acceptance-matrix.md").read_text(encoding="utf-8")
    scenarios = text.partition("## Integrated review")[0]
    assert re.findall(r"^\| ([A-W]) \|", scenarios, re.MULTILINE) == list("ABCDEFGHIJKLMNOPQRSTUVW")
    for file, name in re.findall(r"`([\w./-]+\.(?:py|ts))::([^`]+)`", text):
        folder = repository if file.startswith("frontend/") else repository / "backend" / "tests"
        test = f"def {name}(" if file.endswith(".py") else f'test("{name}"'
        assert test in (folder / file).read_text(encoding="utf-8"), f"{file} has no test {name}"
