"""Fixture plans for the walking skeleton (Stage 1), before any agent designs a real plan.

A brief that asks for a G+1, villa, duplex or two-storey home gets fixtures/plan_g1_villa.json;
anything else gets fixtures/plan_2bhk.json. Callers must label the result as fixture data.
"""

from __future__ import annotations

import copy
import json
import re
from functools import cache
from pathlib import Path
from typing import Any

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"
FIXTURE_FILES = {"2bhk": "plan_2bhk.json", "g1_villa": "plan_g1_villa.json"}

_TWO_FLOOR = re.compile(r"\bg\s*\+\s*1\b|\bvilla\b|\bduplex\b|\btwo[\s-]*stor(e)?y", re.I)


def fixture_key_for_brief(text: str | None) -> str:
    return "g1_villa" if text and _TWO_FLOOR.search(text) else "2bhk"


@cache
def _read(key: str) -> dict[str, Any]:
    with (FIXTURES / FIXTURE_FILES[key]).open(encoding="utf-8") as f:
        return json.load(f)


def load_fixture_plan(key: str) -> dict[str, Any]:
    """A fresh copy of a fixture plan (callers may change it freely)."""
    if key not in FIXTURE_FILES:
        raise KeyError(f"unknown fixture plan {key!r}")
    return copy.deepcopy(_read(key))
