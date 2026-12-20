"""The sample fixtures match the contract, and their citations say they are samples."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from jsonschema import ValidationError

from contracts.validation import component_validator, response_validator

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"


def load(name: str):
    with (FIXTURES / name).open(encoding="utf-8") as f:
        return json.load(f)


def plan_element_ids() -> set[str]:
    ids: set[str] = set()
    for name in ("plan_2bhk.json", "plan_g1_villa.json"):
        for floor in load(name)["floors"]:
            for kind in ("rooms", "walls", "openings", "columns"):
                ids.update(e["id"] for e in floor[kind])
    return ids


@pytest.mark.parametrize(
    ("name", "path"),
    [
        ("api/findings_sample.json", "/projects/{id}/designs/{v}/findings"),
        ("api/deviation_sample.json", "/projects/{id}/deviations"),
        ("api/boq_sample.json", "/projects/{id}/boq"),
        ("care_sample.json", "/projects/{id}/care"),
    ],
)
def test_fixture_matches_the_response_schema(name, path):
    data = load(name)
    assert data, f"{name} is empty"
    response_validator(path, "get", 200).validate(data)


def test_sample_findings_and_care_say_they_are_fixtures():
    for f in load("api/findings_sample.json"):
        assert f["rule_source"].startswith("FIXTURE"), f
    for t in load("care_sample.json")["care_tasks"]:
        assert t["source_citation"].startswith("FIXTURE"), t


def test_fixture_element_ids_exist_in_the_fixture_plans():
    known = plan_element_ids()
    referenced = [i for f in load("api/findings_sample.json") for i in f["element_ids"]]
    referenced += [d["element_id"] for d in load("api/deviation_sample.json")]
    referenced += [t["element_id"] for t in load("care_sample.json")["care_tasks"]]
    assert set(referenced) <= known, set(referenced) - known


def test_the_validator_catches_drift():
    """Guard against a validator that accepts anything."""
    bad = [{"item": "x", "unit": "m3", "quantity": -1, "stage": "roof"}]
    with pytest.raises(ValidationError):
        response_validator("/projects/{id}/boq", "get", 200).validate(bad)
    with pytest.raises(ValidationError):
        component_validator("Finding").validate(
            {
                "rule_source": "",
                "clause": "c",
                "severity": "info",
                "message": "m",
                "element_ids": [],
            }
        )
    with pytest.raises(ValidationError):  # format "date" is checked
        component_validator("StagePlan").validate(
            {"stage": "s", "crew_size": 1, "planned_start": "soon", "planned_end": "2027-01-01"}
        )


def test_design_response_checks_plan_json_through_the_plan_schema():
    validator = response_validator("/projects/{id}/designs/{v}", "get", 200)
    good = {"plan_json": load("plan_2bhk.json"), "glb_url": None, "findings": []}
    validator.validate(good)
    broken = {**good, "plan_json": {"units": "ft", "floors": []}}
    with pytest.raises(ValidationError):
        validator.validate(broken)


def test_error_responses_fall_back_to_default():
    response_validator("/projects/{id}/boq", "get", 404).validate(
        {"error": {"code": "not_found", "message": "m", "retryable": False}}
    )
    with pytest.raises(ValidationError):
        response_validator("/projects/{id}/boq", "get", 404).validate({"detail": "x"})
