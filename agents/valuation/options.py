"""Value impact of design options, each shown as a range (PRD F8.2).

- ``extra_bedroom``: one more bedroom, adding the average clear area of the design's own
  bedrooms (or ``DEFAULT_BEDROOM_M2`` when it has none). Shown for rent and for sale.
- ``rentable_ground_floor``: for a house of two or more floors, the ground floor let as its own
  unit and the floors above as another, against letting the whole house as one. Rent only. Its
  range adds the two separate rent ranges and takes the whole-house rent at its middle.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from agents.compliance.checks import FloorGeom, words
from agents.valuation.features import BEDROOM_WORDS, DesignFeatures, features_of
from agents.valuation.listings import Listing
from agents.valuation.model import NoEstimate, fit

# Naksha's own assumption, used only when the design has no bedroom to copy: a 3.0 x 3.2 m room.
DEFAULT_BEDROOM_M2 = 9.6


def bedroom_area(floors: list[FloorGeom]) -> tuple[float, str]:
    areas = [r.area for f in floors for r in f.rooms if words(r.type) & BEDROOM_WORDS]
    if areas:
        avg = round(sum(areas) / len(areas), 2)
        return avg, f"the average clear area of this design's {len(areas)} bedroom(s)"
    return DEFAULT_BEDROOM_M2, "Naksha's assumption of a 3.0 x 3.2 m room (no bedroom to copy)"


def _unavailable(option: str, label: str, kind: str, reason: str) -> dict[str, Any]:
    return {"option": option, "label": label, "kind": kind, "available": False, "reason": reason}


def extra_bedroom(
    floors: list[FloorGeom], design: DesignFeatures, listings: list[Listing], locality: str | None
) -> list[dict[str, Any]]:
    area, why = bedroom_area(floors)
    new = replace(
        design,
        bedrooms=design.bedrooms + 1,
        carpet_area_m2=round(design.carpet_area_m2 + area, 2),
    )
    label = "Add one bedroom"
    out = []
    for kind in ("rent", "sale"):
        try:
            f = fit(listings, kind, locality)
        except NoEstimate as exc:
            out.append(_unavailable("extra_bedroom", label, kind, str(exc)))
            continue
        out.append(
            {
                "option": "extra_bedroom",
                "label": label,
                "kind": kind,
                "available": True,
                "method": f.method,
                "change": {"bedrooms": 1, "carpet_area_m2": area},
                "assumption": f"Adds {area:g} m2: {why}.",
                **f.change(design, new),
            }
        )
    return out


def rentable_ground_floor(
    floors: list[FloorGeom], design: DesignFeatures, listings: list[Listing], locality: str | None
) -> dict[str, Any]:
    label = "Let the ground floor as its own unit"
    if len(floors) < 2:
        return _unavailable("rentable_ground_floor", label, "rent", "the design has one floor")
    ground, upper = features_of(floors[:1]), features_of(floors[1:])
    if ground.carpet_area_m2 <= 0 or upper.carpet_area_m2 <= 0:
        return _unavailable("rentable_ground_floor", label, "rent", "a part has no rooms")
    try:
        f = fit(listings, "rent", locality)
    except NoEstimate as exc:
        return _unavailable("rentable_ground_floor", label, "rent", str(exc))
    whole, g, u = f.predict(design), f.predict(ground), f.predict(upper)
    mid = whole["middle_inr"]
    return {
        "option": "rentable_ground_floor",
        "label": label,
        "kind": "rent",
        "available": True,
        "method": f.method,
        "change": {
            "ground_floor": {"carpet_area_m2": ground.carpet_area_m2, "bedrooms": ground.bedrooms},
            "upper_floors": {"carpet_area_m2": upper.carpet_area_m2, "bedrooms": upper.bedrooms},
        },
        "assumption": (
            "Two separate lettings against one; the whole-house rent is taken at its middle. "
            "A separate unit may need its own entrance, kitchen and approvals: not checked here."
        ),
        "middle_inr": g["middle_inr"] + u["middle_inr"] - mid,
        "low_inr": g["low_inr"] + u["low_inr"] - mid,
        "high_inr": g["high_inr"] + u["high_inr"] - mid,
    }


def design_options(
    floors: list[FloorGeom], design: DesignFeatures, listings: list[Listing], locality: str | None
) -> list[dict[str, Any]]:
    return [
        *extra_bedroom(floors, design, listings, locality),
        rentable_ground_floor(floors, design, listings, locality),
    ]
