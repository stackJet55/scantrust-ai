"""UI-05, PR-05: one permission covers one recipient, one kind of data and one site."""

from dataclasses import replace

import pytest

from app.contracts.actions import DataScope, Decision, DisclosureDecision
from app.services.consent import disclosure_for, permission, record_decisions
from app.tools.simulated import build_simulated_registry
from tests.conftest import SCENARIO


@pytest.fixture
def tool():
    return build_simulated_registry(SCENARIO).get("reputation", "fixture-reputation-a")


def decide(option, decision, clock):
    answer = DisclosureDecision(disclosure_id=option.disclosure_id, decision=decision)
    return record_decisions([option], [answer], clock())


def test_a_grant_covers_sibling_hosts_and_nothing_else(tool, clock):
    granted = decide(disclosure_for(tool, "example.com"), "allow", clock)
    assert permission(granted, disclosure_for(tool, "example.com")) == Decision.ALLOW
    assert permission(granted, disclosure_for(tool, "example.org")) is None
    original = tool.provider
    for change in (
        {"provider_id": "other"},
        {"data_scope": DataScope.HOSTNAME},
        {"fields": ("full address", "visit time")},
    ):
        tool.provider = replace(original, **change)
        assert permission(granted, disclosure_for(tool, "example.com")) is None


def test_a_refusal_follows_the_provider_and_kind_of_data(tool, clock):
    refused = decide(disclosure_for(tool, "example.com"), "deny", clock)
    assert permission(refused, disclosure_for(tool, "example.org")) == Decision.DENY
    tool.provider = replace(tool.provider, data_scope=DataScope.HOSTNAME)
    assert permission(refused, disclosure_for(tool, "example.org")) is None


def test_a_later_answer_for_the_same_disclosure_wins(tool, clock):
    option = disclosure_for(tool, "example.com")
    history = decide(option, "deny", clock) + decide(option, "allow", clock)
    assert permission(history, option) == Decision.ALLOW
