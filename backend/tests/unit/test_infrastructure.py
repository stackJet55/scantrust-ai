"""The AWS templates fit the code (FRD NFR-01 to NFR-03). cfn-lint checks them on their own."""

import json
import logging
import re
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from app.config import Settings
from app.contracts.reports import InvestigationStatus, StopReason
from app.services.dispatch import LambdaDispatcher
from app.services.events import FAULTS, Event, InMemoryEvents, record_safely
from app.services.maintenance import maintain
from app.services.quotas import InMemoryQuotas
from app.storage.repository import InMemoryRepository

ROOT = Path(__file__).parents[3]
NOW = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)


class Loader(yaml.SafeLoader):
    """Reads the short forms of CloudFormation, so !Ref Stage becomes {"Ref": "Stage"}."""


def short_form(loader, name, node):
    if isinstance(node, yaml.ScalarNode):
        return {name: loader.construct_scalar(node)}
    return {name: loader.construct_sequence(node, deep=True)}


Loader.add_multi_constructor("!", short_form)
TEMPLATE = yaml.load((ROOT / "infra/aws/service.yaml").read_bytes(), Loader)  # noqa: S506


def of_type(kind: str) -> dict[str, dict]:
    found = TEMPLATE["Resources"].items()
    return {name: item["Properties"] for name, item in found if item["Type"] == kind}


FUNCTIONS = of_type("AWS::Lambda::Function")
KEYS = {"VIRUSTOTAL_API_KEY", "WEB_RISK_API_KEY", "GEMINI_API_KEY"}
EXAMPLE = dict(
    line.split("=", 1)
    for line in json.loads((ROOT / "infra/aws/parameters.example.json").read_bytes())
)
LIVE = {
    "ProviderSecret": "keys",
    "ResolverName": "Example DNS",
    "ResolverAddresses": "192.0.2.53,192.0.2.54",
    "ResolverNotice": "Keeps nothing",
    "VirusTotal": "true",
    "VirusTotalNotice": "Keeps the address",
    "WebRisk": "true",
    "WebRiskNotice": "Keeps the address",
    "Gemini": "true",
    "GeminiModel": "model-1",
    "GeminiNotice": "Keeps nothing",
}


def work_out(value, given: dict):
    match value:
        case {"Ref": name}:
            return str(given[name])
        case {"Sub": text}:
            return re.sub(r"\$\{(\w+)\}", lambda name: str(given[name[1]]), text)
        case {"Equals": [left, right]}:
            return work_out(left, given) == str(right)
        case {"If": [condition, yes, no]}:
            chosen = work_out(TEMPLATE["Conditions"][condition], given)
            return work_out(yes if chosen else no, given)
    return value


def environment(function: str, given: dict) -> dict[str, str]:
    """What a function finds when it starts. Secrets stay references."""
    variables = FUNCTIONS[function]["Environment"]["Variables"]
    return {k: work_out(v, EXAMPLE | given) for k, v in variables.items()}


def test_the_example_answers_every_parameter():
    assert set(EXAMPLE) == set(TEMPLATE["Parameters"])
    for name, rule in TEMPLATE["Parameters"].items():
        value = EXAMPLE[name]
        assert re.fullmatch(rule.get("AllowedPattern", ".*"), value), name
        assert value in rule.get("AllowedValues", [value]), name
        assert str(rule.get("Default", value)) == value, name


# Functions


@pytest.mark.parametrize("given", [{}, LIVE], ids=["no provider", "every provider"])
@pytest.mark.parametrize("name", FUNCTIONS)
def test_a_function_starts_with_the_settings_of_the_template(name, given):
    module, _, attribute = FUNCTIONS[name]["ImageConfig"]["Command"][0].rpartition(".")
    source = (ROOT / "backend" / (module.replace(".", "/") + ".py")).read_text()
    assert re.search(rf"^(def )?{attribute}\b", source, re.MULTILINE)

    class Reader(dict):
        asked = {"SECRETS_REVISION"}  # only there to make CloudFormation read a secret again

        def get(self, key, default=None):
            self.asked.add(key)
            return super().get(key, default)

    env = Reader(environment(name, given), AWS_REGION="eu-central-1")
    settings = Settings.from_env(env)
    assert set(env) <= env.asked
    assert (settings.environment, settings.worker_mode) == ("production", "lambda")
    if name == "WorkerFunction":
        settings.require_keys()
    else:
        assert not KEYS & set(env)


def test_the_api_offers_exactly_what_the_worker_does():
    api, worker = environment("ApiFunction", LIVE), environment("WorkerFunction", LIVE)
    assert {k for k, v in api.items() if worker.get(k) != v} == {"CORS_ORIGINS"}
    assert {k for k, v in worker.items() if api.get(k) != v} == KEYS


def test_time_limits_fit_the_scan_and_the_log(policy):
    limits = {name: function["Timeout"] for name, function in FUNCTIONS.items()}
    assert limits["WorkerFunction"] > policy.limits.investigation_deadline_seconds
    assert limits["MaintenanceFunction"] < 60
    assert [log["RetentionInDays"] for log in of_type("AWS::Logs::LogGroup").values()] == [7]
    for calls in of_type("AWS::Lambda::EventInvokeConfig").values():
        assert (calls["MaximumRetryAttempts"], calls["MaximumEventAgeInSeconds"]) == (0, 60)


def test_functions_may_only_log_and_call_the_worker():
    log = ({"logs:CreateLogStream", "logs:PutLogEvents"}, "Logs.Arn")
    call = ({"lambda:InvokeFunction"}, "WorkerFunction.Arn")
    allowed = {"ApiRole": [log, call], "WorkerRole": [log], "MaintenanceRole": [log, call]}
    found = {}
    for name, role in of_type("AWS::IAM::Role").items():
        assert "ManagedPolicyArns" not in role
        statements = [s for p in role["Policies"] for s in p["PolicyDocument"]["Statement"]]
        found[name] = [
            ({s["Action"]} if isinstance(s["Action"], str) else set(s["Action"]),
             s["Resource"]["GetAtt"])
            for s in statements
        ]  # fmt: skip
    assert found == allowed
    assert {f["Role"]["GetAtt"] for f in FUNCTIONS.values()} == {f"{name}.Arn" for name in allowed}


# Metrics. The filters are evaluated here as CloudWatch describes them: && binds before ||.


def holds(term: str, line: dict) -> bool:
    field, test, value = re.fullmatch(r"\$\.(\w+) (NOT EXISTS|=|>=) ?(.*)", term).groups()
    if test == "NOT EXISTS":
        return field not in line
    if test == ">=":
        return line.get(field, -1) >= int(value)
    found, wanted = str(line.get(field, "")), value.strip('"')
    return found.startswith(wanted[:-1]) if wanted.endswith("*") else found == wanted


def metrics(line: dict) -> dict[str, int]:
    """What one line of the log adds to the metrics."""
    counted = {}
    for item in of_type("AWS::Logs::MetricFilter").values():
        either = item["FilterPattern"].strip("{} ").split("||")
        if any(all(holds(term.strip(" ()"), line) for term in g.split("&&")) for g in either):
            [metric] = item["MetricTransformations"]
            field = re.fullmatch(r"\$\.(\w+)", metric["MetricValue"])
            counted[metric["MetricName"]] = line[field[1]] if field else int(metric["MetricValue"])
    return counted


@pytest.fixture
def last_line(caplog):
    """The newest line with its fields, which is what AWS Lambda writes as JSON."""
    caplog.set_level(logging.INFO)
    return lambda: vars(caplog.records[-1]) | {"message": caplog.records[-1].getMessage()}


DONE, FAILED = InvestigationStatus.COMPLETED, InvestigationStatus.FAILED


@pytest.mark.parametrize(
    ("status", "reason", "expected"),
    [
        (DONE, StopReason.QUESTIONS_RESOLVED, {"CompletedScans": 1, "ScanTime": 2100}),
        (DONE, StopReason.DEADLINE, {"CompletedScans": 1, "ScanTime": 2100, "LateScans": 1}),
        (DONE, StopReason.COORDINATION_FAILURE,
         {"CompletedScans": 1, "ScanTime": 2100, "FailedScans": 1}),
        (FAILED, StopReason.QUESTIONS_RESOLVED, {"FailedScans": 1}),
        (InvestigationStatus.CANCELLED, StopReason.CANCELLED, {}),
    ],
)  # fmt: skip
def test_every_way_to_finish_is_counted(status, reason, expected, last_line):
    record_safely(InMemoryEvents(), Event(NOW, status.value, reason.value, duration_ms=2100))
    assert metrics(last_line()) == expected


def test_checks_count_only_when_a_provider_is_in_trouble(last_line):
    counted = {}
    for code in [None, "nxdomain", *FAULTS]:
        outcome = "unavailable" if code else "completed"
        event = Event(NOW, outcome, code, check="dns", provider="example", duration_ms=40)
        record_safely(InMemoryEvents(), event)
        counted[code] = metrics(last_line())
    assert counted.pop(None) == counted.pop("nxdomain") == {}
    assert {code for code, found in counted.items() if found == {"UsedUpAllowance": 1}} == {
        "quota",
        "provider_rate_limited",
    }
    assert all(len(found) == 1 for found in counted.values())
    named = re.findall(r'\$\.code = "(\w+)"', str(of_type("AWS::Logs::MetricFilter")))
    assert set(named) <= FAULTS | set(StopReason)


def test_the_minute_job_reports_every_run(last_line):
    maintain(InMemoryRepository(), InMemoryQuotas(), InMemoryEvents(), print, NOW)
    assert metrics(last_line()) == {"RestartedScans": 0}
    assert metrics({"message": "finish_failed id=inv-1 error=KeyError"}) == {"FailedScans": 1}


def test_a_worker_that_cannot_be_called_raises_the_alarm(last_line):
    def refuse(**_):
        raise ConnectionError

    client = SimpleNamespace(invoke=refuse)
    assert not LambdaDispatcher(client, "worker").send("inv-1")
    assert metrics(last_line()) == {"FailedScans": 1}


def test_every_alarm_watches_a_metric_that_exists_and_tells_someone():
    alarms = of_type("AWS::CloudWatch::Alarm")
    own = {
        item["MetricTransformations"][0]["MetricName"]
        for item in of_type("AWS::Logs::MetricFilter").values()
    }
    watched = {a["MetricName"] for a in alarms.values() if a["Namespace"] != "AWS/Lambda"}
    assert watched <= own
    for name, alarm in alarms.items():
        assert alarm["AlarmActions"] == alarm["OKActions"] == [{"Ref": "Alerts"}], name
        breaching = alarm["TreatMissingData"] == "breaching"
        assert breaching == (name == "MinuteJobStopped"), name
