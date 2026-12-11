"""Architect: turns a brief into a validated plan_json.

Stage 1 (walking skeleton): no model designs anything yet. ``design`` picks a fixture plan
(see agents/common/fixture_plans.py), validates it like every other write, and labels it
``data_source="fixture"``. Stage 2 replaces the fixture pick with real plan generation; the
return shape stays the same.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Any

from agents.common.fixture_plans import fixture_key_for_brief, load_fixture_plan
from agents.common.plan_validator import validate_plan


class DesignError(Exception):
    """The architect could not produce a valid plan."""


@dataclass(frozen=True)
class Design:
    plan_json: dict[str, Any]
    data_source: str
    source_name: str
    warnings: tuple[str, ...] = ()


def design(brief: str) -> Design:
    """A validated plan for ``brief``. Raises DesignError if the plan fails validation."""
    key = fixture_key_for_brief(brief)
    plan = load_fixture_plan(key)
    result = validate_plan(plan)
    if not result.ok:
        raise DesignError(f"plan failed validation: {', '.join(sorted(result.codes()))}")
    return Design(
        plan_json=plan,
        data_source="fixture",
        source_name=key,
        warnings=tuple(sorted({w.code for w in result.warnings})),
    )


def summarize(plan: dict[str, Any]) -> dict[str, Any]:
    """A short description of a plan for a model to talk about (not the whole plan)."""
    floors = []
    for floor in sorted(plan["floors"], key=lambda f: f["level"]):
        rooms = Counter(r["type"] for r in floor["rooms"])
        floors.append({"level": floor["level"], "rooms": dict(sorted(rooms.items()))})
    return {"units": plan["units"], "floor_count": len(floors), "floors": floors}
