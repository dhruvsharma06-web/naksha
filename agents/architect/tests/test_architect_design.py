"""Architect (S1.2): validated fixture plans, labelled as fixtures."""

from __future__ import annotations

import pytest

from agents.architect import design as design_module
from agents.architect.design import DesignError, design, summarize
from agents.common.fixture_plans import fixture_key_for_brief, load_fixture_plan
from agents.common.plan_validator import validate_plan


@pytest.mark.parametrize(
    ("brief", "key"),
    [
        ("2BHK on a 30x40 plot", "2bhk"),
        ("G+1 house", "g1_villa"),
        ("g + 1", "g1_villa"),
        ("a villa", "g1_villa"),
        ("Duplex please", "g1_villa"),
        ("two-storey", "g1_villa"),
        ("two storey", "g1_villa"),
        ("big village plot", "2bhk"),  # "villa" only as a whole word
        ("G+10 tower", "2bhk"),
        ("", "2bhk"),
        (None, "2bhk"),
    ],
)
def test_fixture_key_for_brief(brief, key):
    assert fixture_key_for_brief(brief) == key


def test_design_returns_a_valid_labelled_fixture():
    result = design("G+1 with puja room")
    assert result.data_source == "fixture"
    assert result.source_name == "g1_villa"
    assert validate_plan(result.plan_json).ok
    assert result.plan_json == load_fixture_plan("g1_villa")


def test_design_returns_independent_copies():
    first = design("2bhk")
    first.plan_json["units"] = "ft"
    assert design("2bhk").plan_json["units"] == "m"


def test_design_refuses_a_plan_that_fails_validation(monkeypatch):
    def broken(_key):
        plan = load_fixture_plan("2bhk")
        plan["floors"][0]["rooms"][1]["polygon"] = plan["floors"][0]["rooms"][0]["polygon"]
        return plan

    monkeypatch.setattr(design_module, "load_fixture_plan", broken)
    with pytest.raises(DesignError, match="plan failed validation"):
        design("2bhk")


def test_summarize_counts_rooms_per_floor():
    summary = summarize(load_fixture_plan("g1_villa"))
    assert summary["units"] == "m"
    assert summary["floor_count"] == 2
    assert [f["level"] for f in summary["floors"]] == [0, 1]
    assert summary["floors"][1]["rooms"]["bedroom"] == 3
    assert summary["floors"][0]["rooms"]["puja"] == 1


def test_unknown_fixture_key():
    with pytest.raises(KeyError):
        load_fixture_plan("castle")
