"""What the valuation needs to know about a design, measured from plan_json.

Carpet area is the sum of each room's clear area inside the wall faces, leaving out open-air
spaces (balconies, terraces, verandahs). That follows the RERA idea of carpet area (usable floor
inside the walls, without balconies), worked out from the drawing; it is not a surveyed figure.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from agents.common.plan_validator import validate_plan
from agents.compliance.checks import FloorGeom, build_floor, words
from agents.cost.boq import InvalidPlan

BATH_KINDS = {"bath", "wc", "bath_wc"}
BEDROOM_WORDS = {"bedroom", "bed"}


@dataclass(frozen=True)
class DesignFeatures:
    carpet_area_m2: float
    bedrooms: int
    bathrooms: int
    floors: int


def _measure(floors: list[FloorGeom]) -> DesignFeatures:
    rooms = [r for f in floors for r in f.rooms]
    return DesignFeatures(
        carpet_area_m2=round(sum(r.area for r in rooms if r.kind != "open_air"), 2),
        bedrooms=sum(1 for r in rooms if words(r.type) & BEDROOM_WORDS),
        bathrooms=sum(1 for r in rooms if r.kind in BATH_KINDS),
        floors=len(floors),
    )


def floor_geoms(plan: Any) -> list[FloorGeom]:
    """Validate the plan, then build every floor's geometry, lowest first."""
    result = validate_plan(plan)
    if not result.ok:
        raise InvalidPlan(result.errors)
    return [build_floor(f) for f in sorted(plan["floors"], key=lambda f: f["level"])]


def design_features(plan: Any) -> DesignFeatures:
    """Carpet area, bedrooms, bathrooms and floors of the whole design."""
    return _measure(floor_geoms(plan))


def features_of(floors: list[FloorGeom]) -> DesignFeatures:
    """The same measures for some of the floors, e.g. the ground floor as its own unit."""
    return _measure(floors)
