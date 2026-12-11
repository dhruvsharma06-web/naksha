"""Tests for contracts/plan.schema.json against CONTRACT.md v1.0."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

SCHEMA_PATH = Path(__file__).resolve().parents[1] / "plan.schema.json"

# The example from the PRD's plan_json summary.
PRD_EXAMPLE = {
    "units": "m",
    "floors": [
        {
            "level": 0,
            "rooms": [
                {"id": "r1", "type": "kitchen", "polygon": [[0, 0], [3, 0], [3, 3.6], [0, 3.6]]}
            ],
            "walls": [{"id": "w1", "from": [0, 0], "to": [3, 0], "thickness": 0.23}],
            "openings": [
                {
                    "id": "o1",
                    "wall": "w1",
                    "type": "window",
                    "offset": 1.2,
                    "width": 1.2,
                    "sill": 0.9,
                    "head": 2.1,
                }
            ],
            "columns": [{"id": "c1", "at": [0, 0], "size": [0.23, 0.38]}],
        }
    ],
}


@pytest.fixture(scope="module")
def validator() -> Draft202012Validator:
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


def mutated(fn):
    plan = copy.deepcopy(PRD_EXAMPLE)
    fn(plan)
    return plan


def test_schema_is_valid_draft_2020_12(validator):
    assert validator is not None


def test_prd_example_is_valid(validator):
    assert list(validator.iter_errors(PRD_EXAMPLE)) == []


@pytest.mark.parametrize(
    "name, change",
    [
        ("units must be metres", lambda p: p.update(units="ft")),
        ("at least one floor", lambda p: p.update(floors=[])),
        (
            "room needs 3+ points",
            lambda p: p["floors"][0]["rooms"][0].update(polygon=[[0, 0], [1, 0]]),
        ),
        (
            "point has exactly 2 numbers",
            lambda p: p["floors"][0]["columns"][0].update(at=[0, 0, 0]),
        ),
        (
            "opening type is door|window",
            lambda p: p["floors"][0]["openings"][0].update(type="arch"),
        ),
        ("wall thickness > 0", lambda p: p["floors"][0]["walls"][0].update(thickness=0)),
        ("negative level rejected", lambda p: p["floors"][0].update(level=-1)),
        ("unknown field rejected", lambda p: p["floors"][0]["rooms"][0].update(colour="red")),
        ("missing openings list", lambda p: p["floors"][0].pop("openings")),
        ("id must be lowercase slug", lambda p: p["floors"][0]["rooms"][0].update(id="Room 1")),
    ],
)
def test_invalid_plans_are_rejected(validator, name, change):
    assert list(validator.iter_errors(mutated(change))), f"expected rejection: {name}"
