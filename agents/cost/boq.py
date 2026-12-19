"""Bill of quantities (BOQ) takeoff from plan_json.

``takeoff(plan)`` validates the plan, then measures it and returns contract BOQ lines
``[{item, unit, quantity, stage}]`` (CONTRACT.md: ``GET /projects/{id}/boq``). Pure code, no model:
every number here can be checked by hand.

How the plan is measured
- Walls are rectangles around their centre-line. An end that meets another wall is stretched to
  that wall's far face, so corners are filled and nothing is counted twice: the masonry footprint
  is the union of the rectangles. Thicker walls own the junctions they share with thinner ones.
  Junctions are assumed square: where walls meet at another angle a sliver of a few cm² is
  missed or added.
- Column footprints are cut out of the masonry and measured as RCC.
- Wall faces for plaster and paint are the outline of walls plus columns. The part on the
  building's outer edge is external, the rest internal.
- Rooms are drawn to wall centre-lines, so floor areas subtract the walls from each room.

What is not measured yet is listed in ``NOT_MEASURED``. Plaster deducts every opening in full on
each plastered face and adds no reveals (IS 1200 has size-based rules; not applied yet).
"""

from __future__ import annotations

import math
import re
from collections import defaultdict
from dataclasses import dataclass
from typing import Any

from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import unary_union

from agents.common.plan_validator import STAIR_TYPES, Issue, validate_plan


@dataclass(frozen=True)
class Assumption:
    value: float
    unit: str
    note: str


# Every number the takeoff assumes, with where it comes from. plan_json has no heights yet.
ASSUMPTIONS: dict[str, Assumption] = {
    "storey_height": Assumption(
        3.0,
        "m",
        "Floor-to-floor height. Same value as the web 3D view (web/lib/plan/geometry.ts).",
    ),
    "slab_thickness": Assumption(
        0.15,
        "m",
        "RCC floor and roof slab. Homes commonly use 125 to 150 mm; confirm with the structural "
        "design.",
    ),
    "lintel_depth": Assumption(0.15, "m", "RCC lintel over every door and window."),
    "lintel_bearing": Assumption(
        0.15, "m", "Lintel length past each side of an opening, cut short at the wall's ends."
    ),
}

NOT_MEASURED = (
    "foundations and plinth",
    "beams",
    "staircase flights",
    "parapets, roofing and waterproofing",
    "plumbing and electrical",
    "skirting, window grills and fittings",
    "plaster reveals at openings (openings are deducted in full on each face)",
)

STAGES = ("structure", "masonry", "doors_windows", "plastering", "flooring", "painting")
WET_ROOM_TYPES = frozenset({"toilet", "bath", "bathroom", "wc", "washroom", "wash", "utility"})
TOUCH_TOL_M = 0.01  # a wall end this close to another wall meets it (validator: SNAP_TOL_M)
EDGE_TOL_M = 1e-3  # how close a wall face must be to the building outline to count as external


class InvalidPlan(ValueError):
    """The plan failed validation; ``issues`` says why."""

    def __init__(self, issues: list[Issue]) -> None:
        self.issues = issues
        first = "; ".join(f"[{i.code}] {i.message}" for i in issues[:3])
        more = f" (+{len(issues) - 3} more)" if len(issues) > 3 else ""
        super().__init__(f"plan is not valid: {first}{more}")


def _a(name: str) -> float:
    return ASSUMPTIONS[name].value


def wall_height() -> float:
    """Clear height of masonry: floor-to-floor height less the slab above."""
    return _a("storey_height") - _a("slab_thickness")


# ---------------------------------------------------------------------------
# geometry


def _unit(w: dict) -> tuple[float, float, float]:
    (x1, y1), (x2, y2) = w["from"], w["to"]
    length = math.dist((x1, y1), (x2, y2))
    return (x2 - x1) / length, (y2 - y1) / length, length


def _end_extension(end: tuple[float, float], wall: dict, walls: list[dict]) -> float:
    """How far to stretch a wall end: to the far face of the thickest wall it runs into.

    Walls in line with this one are skipped: a straight run split in two needs no stretch.
    """
    ux, uy, _ = _unit(wall)
    p = Point(end)
    ext = 0.0
    for other in walls:
        if other is wall:
            continue
        ox, oy, _ = _unit(other)
        if abs(ux * oy - uy * ox) < 1e-9:  # parallel
            continue
        if LineString([other["from"], other["to"]]).distance(p) <= TOUCH_TOL_M:
            ext = max(ext, other["thickness"] / 2)
    return ext


def wall_rectangle(wall: dict, walls: list[dict]) -> Polygon:
    """The wall's footprint, stretched at the ends that meet other walls."""
    ux, uy, _ = _unit(wall)
    nx, ny = -uy, ux
    half = wall["thickness"] / 2
    e0 = _end_extension(tuple(wall["from"]), wall, walls)
    e1 = _end_extension(tuple(wall["to"]), wall, walls)
    ax, ay = wall["from"][0] - ux * e0, wall["from"][1] - uy * e0
    bx, by = wall["to"][0] + ux * e1, wall["to"][1] + uy * e1
    return Polygon(
        [
            (ax + nx * half, ay + ny * half),
            (bx + nx * half, by + ny * half),
            (bx - nx * half, by - ny * half),
            (ax - nx * half, ay - ny * half),
        ]
    )


def column_rectangle(col: dict) -> Polygon:
    """Columns are axis-aligned, centred on ``at``, ``size`` = [x, y] (as the web viewer draws)."""
    (cx, cy), (sx, sy) = col["at"], col["size"]
    return box(cx - sx / 2, cy - sy / 2, cx + sx / 2, cy + sy / 2)


def _filled(geom: Any) -> Any:
    """The geometry with its holes filled: everything inside its outer edges."""
    polys = list(geom.geoms) if hasattr(geom, "geoms") else [geom]
    return unary_union([Polygon(p.exterior) for p in polys if not p.is_empty])


def _edges(geom: Any) -> Any:
    """The boundary of a shape; an empty line for an empty shape (floors without walls)."""
    return LineString() if geom.is_empty else geom.boundary


def opening_face_area(op: dict) -> float:
    """Area of the hole on one face of the wall, up to the wall's clear height."""
    return op["width"] * max(0.0, min(op["head"], wall_height()) - op["sill"])


def _lintel_span(op: dict, wall: dict) -> tuple[float, float]:
    """Where the lintel runs, as distances along the wall from ``from``."""
    _, _, length = _unit(wall)
    bearing = _a("lintel_bearing")
    return max(0.0, op["offset"] - bearing), min(length, op["offset"] + op["width"] + bearing)


def lintel_volume(op: dict, wall: dict) -> float:
    start, end = _lintel_span(op, wall)
    depth = max(0.0, min(_a("lintel_depth"), wall_height() - op["head"]))
    return max(0.0, end - start) * depth * wall["thickness"]


def _masonry_share(wall: dict, start: float, end: float, cols: Any) -> float:
    """Share of the wall between two distances along it that is masonry, not column.

    Column footprints are already cut out of the masonry, so an opening or lintel that runs into
    a column is deducted only for the part outside it.
    """
    if end - start <= 0 or cols.is_empty:
        return 1.0
    ux, uy, _ = _unit(wall)
    nx, ny = -uy * wall["thickness"] / 2, ux * wall["thickness"] / 2
    (x, y) = wall["from"]
    ax, ay, bx, by = x + ux * start, y + uy * start, x + ux * end, y + uy * end
    span = Polygon([(ax + nx, ay + ny), (bx + nx, by + ny), (bx - nx, by - ny), (ax - nx, ay - ny)])
    return span.difference(cols).area / span.area


def is_wet(room_type: str) -> bool:
    """Wet room by any word of its type: 'attached_toilet', 'common bath', 'toilet-bath'."""
    return any(word in WET_ROOM_TYPES for word in re.split(r"[_\-\s]+", room_type.strip().lower()))


@dataclass
class FloorTakeoff:
    """Raw measurements of one floor, before rounding. Exposed for tests and for the agent."""

    level: int
    masonry_area_by_thickness: dict[float, float]  # m², footprint after columns are cut out
    opening_volume_by_thickness: dict[float, float]  # m³ of masonry removed for openings
    lintel_volume_by_thickness: dict[float, float]  # m³
    column_volume: float  # m³
    slab_area: float  # m²
    external_face_length: float  # m of wall face on the building's outer edge
    internal_face_length: float  # m
    external_opening_area: float  # m² to deduct from external plaster
    internal_opening_area: float  # m² to deduct from internal plaster
    floor_area_wet: float  # m², clear
    floor_area_dry: float  # m², clear
    openings: list[dict]


def measure_floor(floor: dict, has_floor_above: bool) -> FloorTakeoff:
    walls = floor["walls"]
    by_id = {w["id"]: w for w in walls}
    rects = {w["id"]: wall_rectangle(w, walls) for w in walls}
    cols = unary_union([column_rectangle(c) for c in floor["columns"]])
    solid = unary_union([*rects.values(), cols])  # walls and columns together
    rooms = {r["id"]: Polygon(r["polygon"]) for r in floor["rooms"]}
    outline = _filled(unary_union([*rooms.values(), solid]))

    # masonry footprint by wall thickness, thickest first
    area_by_t: dict[float, float] = {}
    taken: Any = Polygon()
    for t in sorted({w["thickness"] for w in walls}, reverse=True):
        group = unary_union([rects[w["id"]] for w in walls if w["thickness"] == t])
        mine = group.difference(taken)
        taken = taken.union(group)
        area_by_t[t] = mine.difference(cols).area

    # faces: the outline of walls + columns, split into the building's outer edge and the rest
    edge = _edges(outline).buffer(EDGE_TOL_M)
    total_face = _edges(solid).length
    external_face = _edges(solid).intersection(edge).length

    def is_external(wall: dict) -> bool:
        """True when one long side of the wall lies on the building's outer edge.

        Only the sides count: the stretched end of an inner wall reaches the outer face too.
        """
        ux, uy, _ = _unit(wall)
        nx, ny = -uy * wall["thickness"] / 2, ux * wall["thickness"] / 2
        (x1, y1), (x2, y2) = wall["from"], wall["to"]
        sides = [
            LineString([(x1 + s * nx, y1 + s * ny), (x2 + s * nx, y2 + s * ny)]) for s in (1, -1)
        ]
        return any(side.intersection(edge).length > TOUCH_TOL_M for side in sides)

    opening_vol: dict[float, float] = defaultdict(float)
    lintel_vol: dict[float, float] = defaultdict(float)
    ext_open = int_open = 0.0
    for op in floor["openings"]:
        wall = by_id[op["wall"]]
        face = opening_face_area(op)
        in_masonry = _masonry_share(wall, op["offset"], op["offset"] + op["width"], cols)
        opening_vol[wall["thickness"]] += face * wall["thickness"] * in_masonry
        lintel_share = _masonry_share(wall, *_lintel_span(op, wall), cols)
        lintel_vol[wall["thickness"]] += lintel_volume(op, wall) * lintel_share
        if is_external(wall):
            ext_open += face
            int_open += face
        else:
            int_open += 2 * face

    wet = dry = 0.0
    stair_area = 0.0
    for r in floor["rooms"]:
        clear = rooms[r["id"]].difference(solid).area
        kind = r["type"].strip().lower()
        if kind in STAIR_TYPES:
            # the clear stairwell: the slab still bears on the walls around it
            stair_area += clear
        elif is_wet(kind):
            wet += clear
        else:
            dry += clear

    column_volume = sum(c["size"][0] * c["size"][1] for c in floor["columns"]) * wall_height()
    slab_area = outline.area - (stair_area if has_floor_above else 0.0)

    return FloorTakeoff(
        level=floor["level"],
        masonry_area_by_thickness=area_by_t,
        opening_volume_by_thickness=dict(opening_vol),
        lintel_volume_by_thickness=dict(lintel_vol),
        column_volume=column_volume,
        slab_area=slab_area,
        external_face_length=external_face,
        internal_face_length=total_face - external_face,
        external_opening_area=ext_open,
        internal_opening_area=int_open,
        floor_area_wet=wet,
        floor_area_dry=dry,
        openings=list(floor["openings"]),
    )


# ---------------------------------------------------------------------------
# BOQ lines


def _mm(metres: float) -> int:
    return round(metres * 1000)


def _natural(text: str) -> list:
    """Sort key that puts 750 before 1000."""
    return [int(part) if part.isdigit() else part for part in re.split(r"(\d+)", text)]


def boq_lines(floors: list[FloorTakeoff]) -> list[dict[str, Any]]:
    """Sum the floors into contract BOQ lines, rounded: m² and m³ to 2 places, counts whole."""
    h = wall_height()
    q: dict[tuple[str, str, str], float] = defaultdict(float)

    for f in floors:
        q[("structure", "RCC columns", "m3")] += f.column_volume
        q[("structure", "RCC slab", "m3")] += f.slab_area * _a("slab_thickness")
        for t, area in f.masonry_area_by_thickness.items():
            net = (
                area * h
                - f.opening_volume_by_thickness.get(t, 0.0)
                - f.lintel_volume_by_thickness.get(t, 0.0)
            )
            q[("masonry", f"Brick masonry, {_mm(t)} mm walls", "m3")] += net
            q[("structure", "RCC lintels", "m3")] += f.lintel_volume_by_thickness.get(t, 0.0)
        ext = f.external_face_length * h - f.external_opening_area
        internal = f.internal_face_length * h - f.internal_opening_area
        ceiling = f.floor_area_wet + f.floor_area_dry
        q[("plastering", "External plaster on walls", "m2")] += ext
        q[("plastering", "Internal plaster on walls", "m2")] += internal
        q[("plastering", "Ceiling plaster", "m2")] += ceiling
        q[("flooring", "Flooring, toilets and wet areas", "m2")] += f.floor_area_wet
        q[("flooring", "Flooring, other rooms", "m2")] += f.floor_area_dry
        q[("painting", "Exterior paint", "m2")] += ext
        q[("painting", "Interior paint, walls", "m2")] += internal
        q[("painting", "Interior paint, ceilings", "m2")] += ceiling
        for op in f.openings:
            name = "Door" if op["type"] == "door" else "Window"
            size = f"{_mm(op['width'])} x {_mm(op['head'] - op['sill'])} mm"
            q[("doors_windows", f"{name}, {size}", "nos")] += 1

    lines = []
    for (stage, item, unit), value in q.items():
        quantity: float = int(value) if unit == "nos" else round(max(value, 0.0), 2)
        if quantity > 0:
            lines.append({"item": item, "unit": unit, "quantity": quantity, "stage": stage})
    lines.sort(key=lambda line: (STAGES.index(line["stage"]), _natural(line["item"])))
    return lines


def measure(plan: Any) -> list[FloorTakeoff]:
    """Validate the plan, then measure every floor. Raises InvalidPlan for a bad plan."""
    result = validate_plan(plan)
    if not result.ok:
        raise InvalidPlan(result.errors)
    levels = {f["level"] for f in plan["floors"]}
    floors = sorted(plan["floors"], key=lambda f: f["level"])
    return [measure_floor(f, f["level"] + 1 in levels) for f in floors]


def takeoff(plan: Any) -> list[dict[str, Any]]:
    """plan_json -> contract BOQ lines ``[{item, unit, quantity, stage}]``."""
    return boq_lines(measure(plan))


def assumptions() -> list[dict[str, Any]]:
    """The assumptions table, for display next to the BOQ."""
    return [
        {"name": k, "value": a.value, "unit": a.unit, "note": a.note}
        for k, a in ASSUMPTIONS.items()
    ]
