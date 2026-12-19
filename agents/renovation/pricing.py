"""Price an owner's renovation change list against the plan (PRD F9.3).

Quantities come from the plan's room polygons and the cost agent's wall height
(``agents.cost.boq``); rates come from the cost agent's cited schedule of rates
(``agents.cost.rates``). A change with no cited rate (new doors or windows, demolition, fittings)
is listed as not priced, with the reason, never guessed.

Change shape: ``{"room": room_id, "kind": <kind>}``, plus ``length_m`` for ``new_partition``.
Kinds:

- ``retile_floor``: the room's clear floor area (wet-area tiles in toilets and baths).
- ``repaint_walls``, ``replaster_walls``: room perimeter x wall height, no deduction for doors
  or windows (an upper bound, said in the notes).
- ``repaint_ceiling``: the room's clear floor area.
- ``new_partition``: a 115 mm brick wall of ``length_m``, plastered and painted both sides.
- ``new_window``, ``new_door``, ``remove_wall``, ``kitchen_platform``: not priced (no cited rate).
"""

from __future__ import annotations

from typing import Any

from shapely.geometry import Polygon

from agents.cost.boq import is_wet, wall_height
from agents.cost.rates import benchmark
from agents.cost.rates import notes as rate_notes

MAX_CHANGES = 50
MAX_PARTITION_M = 20.0
CITY = "mumbai"

# kind -> list of (BOQ item, quantity rule); "area", "perimeter_h" or "partition", "partition_2"
PRICED: dict[str, list[tuple[str, str]]] = {
    "retile_floor": [("<flooring>", "area")],
    "repaint_walls": [("Interior paint, walls", "perimeter_h")],
    "replaster_walls": [("Internal plaster on walls", "perimeter_h")],
    "repaint_ceiling": [("Interior paint, ceilings", "area")],
    "new_partition": [
        ("Brick masonry, 115 mm walls", "partition"),
        ("Internal plaster on walls", "partition_2"),
        ("Interior paint, walls", "partition_2"),
    ],
}
NOT_PRICED = {
    "new_window": "The schedule of rates seed has no cited rate for windows.",
    "new_door": "The schedule of rates seed has no cited rate for doors.",
    "remove_wall": "The schedule of rates seed has no cited rate for demolition.",
    "kitchen_platform": "The schedule of rates seed has no cited rate for a kitchen platform.",
}
KINDS = tuple(PRICED) + tuple(NOT_PRICED)


class BadChanges(ValueError):
    """The change list is not a list of known changes on rooms of the plan."""


def _rooms(plan: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {r["id"]: r for f in plan.get("floors", []) for r in f.get("rooms", [])}


def parse_changes(raw: Any, plan: dict[str, Any]) -> list[dict[str, Any]]:
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_CHANGES:
        raise BadChanges(f"changes must be a list of 1 to {MAX_CHANGES} changes")
    rooms = _rooms(plan)
    out = []
    for i, c in enumerate(raw):
        where = f"changes[{i}]"
        if not isinstance(c, dict):
            raise BadChanges(f"{where} must be an object")
        if c.get("kind") not in KINDS:
            raise BadChanges(f"{where}.kind must be one of: {', '.join(KINDS)}")
        if c.get("room") not in rooms:
            raise BadChanges(f"{where}.room must be the id of a room in the plan")
        change = {"room": c["room"], "kind": c["kind"]}
        if c["kind"] == "new_partition":
            length = c.get("length_m")
            if (
                isinstance(length, bool)
                or not isinstance(length, int | float)
                or not 0 < length <= MAX_PARTITION_M
            ):
                raise BadChanges(f"{where}.length_m must be more than 0 and at most 20 m")
            change["length_m"] = float(length)
        out.append(change)
    return out


def _quantity(rule: str, room: dict[str, Any], change: dict[str, Any], h: float) -> float:
    poly = Polygon(room["polygon"])
    if rule == "area":
        return poly.area
    if rule == "perimeter_h":
        return poly.length * h
    if rule == "partition":
        return change["length_m"] * h
    return 2 * change["length_m"] * h  # partition_2: both faces


def price_changes(plan: dict[str, Any], raw_changes: Any) -> dict[str, Any]:
    """Priced lines, unpriced changes and low / middle / high totals. Raises BadChanges."""
    changes = parse_changes(raw_changes, plan)
    rooms = _rooms(plan)
    h = wall_height()
    lines: list[dict[str, Any]] = []
    not_priced: list[dict[str, Any]] = []
    totals = {"low_inr": 0.0, "median_inr": 0.0, "high_inr": 0.0}
    for n, change in enumerate(changes, start=1):
        room = rooms[change["room"]]
        if change["kind"] in NOT_PRICED:
            not_priced.append({**change, "reason": NOT_PRICED[change["kind"]]})
            continue
        for item, rule in PRICED[change["kind"]]:
            if item == "<flooring>":
                item = (
                    "Flooring, toilets and wet areas"
                    if is_wet(room["type"])
                    else "Flooring, other rooms"
                )
            rate = benchmark(item, CITY)
            if rate is None:  # the seed lost an item: say so rather than guess
                not_priced.append({**change, "reason": f"No cited rate for '{item}'."})
                continue
            qty = round(_quantity(rule, room, change, h), 2)
            line = {
                "change": n,
                "room": change["room"],
                "kind": change["kind"],
                "item": item,
                "unit": rate["unit"],
                "quantity": qty,
                "low_inr": round(qty * rate["low_inr"]),
                "median_inr": round(qty * rate["median_inr"]),
                "high_inr": round(qty * rate["high_inr"]),
                "rate": rate,
            }
            lines.append(line)
            for key in totals:
                totals[key] += line[key]
    return {
        "lines": lines,
        "not_priced": not_priced,
        "totals": {k: round(v) for k, v in totals.items()},
        "notes": [
            f"Wall areas are perimeter x {h:.2f} m wall height with no deduction for doors and "
            "windows, so they are an upper bound.",
            "Prices are for new work only: removing old tiles, plaster or paint is not included.",
            *rate_notes(),
        ],
    }
