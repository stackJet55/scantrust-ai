import json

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
