"""Rule checks on plan_json: DCPR 2034 room rules and Vastu placement. Every finding is cited.

Findings are made only through ``rules.cite`` from the rules in ``rules/*.json``, so each one
names its source, clause and page (no citation, no finding). Numbers come from the rule files.

What is measured, and how
- Clear room: the room polygon minus walls and columns. Rooms may be drawn to wall centre-lines
  or to inner wall faces (agents/common/plan_validator.py); both give the clear room.
- Width: the diameter of the largest circle that fits in the clear room. For a rectangle this is
  its shorter side. For an L-shaped room it is the width of its widest part, so a narrow arm is
  not reported: the check never flags a room that is wide enough, but can miss a narrow arm.
- Sides of an opening: a point just past each face of its wall, as the validator does. A point
  in a room is that room; a point outside the floor's outline, or in an open-air room
  (balcony, verandah, terrace...), is open space. Only openings to open space let in light
  and air (DCPR Regulation 40(1)(c)).
- Directions: plan +y is north (as the web viewer draws plans; docs/decisions.md). Vastu zones
  are Naksha's reading of the guide's "northeast corner", "west side" and so on: the house's
  bounding box (all floors) split into a 3 x 3 grid; a room is in the zone that holds its
  centroid. The main door is the widest door from open air on the ground floor, as the guide
  says the main door should be larger than the other doors.
- Room kinds come from the words of the room ``type`` (``attached_toilet`` is a toilet).
  A ``toilet`` is taken to be a combined bathroom and WC.

Severity: a DCPR rule that the plan breaks is ``blocking``; one the plan may meet with something
plan_json cannot show (a ventilation shaft, an inner courtyard) is a ``warning``. Vastu is advice:
``warning`` where the guide says a room should not be, ``info`` where it only prefers another
place.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from shapely import maximum_inscribed_circle
from shapely.geometry import Point, Polygon
from shapely.ops import unary_union

from agents.common.plan_validator import STAIR_TYPES, validate_plan
from agents.compliance.rules import RULES, SEVERITIES, cite
from agents.cost.boq import InvalidPlan, column_rectangle, wall_rectangle

PROBE_M = 0.05  # how far past a wall face to look for the room or open space beyond
EPS = 1e-3  # measuring tolerance before a shortfall is reported (m, m²)
STACK_MIN_M2 = 0.05  # overlap between floors that puts one room over another
NEXT_TO_M = 0.6  # rooms whose edges run side by side for this long share a wall
NEXT_TO_GAP_M = 0.15  # ... when they are at most this far apart (half the thickest wall)
CIRCLE_TOL_M = 0.0005

HABITABLE_WORDS = frozenset(
    {"living", "dining", "bedroom", "bed", "study", "drawing", "family", "guest", "hall", "lounge"}
)
WORSHIP_WORDS = frozenset({"puja", "pooja", "prayer", "worship", "temple", "mandir"})
STORE_WORDS = frozenset({"store", "storeroom", "storage"})
OPEN_AIR_WORDS = frozenset({"balcony", "verandah", "veranda", "sitout", "terrace", "porch"})
WET_KINDS = frozenset({"bath", "wc", "bath_wc"})
ZONE_NAMES = {
    "NW": "northwest",
    "N": "north",
    "NE": "northeast",
    "W": "west",
    "C": "centre",
    "E": "east",
    "SW": "southwest",
    "S": "south",
    "SE": "southeast",
}
NOT_CHECKED = (
    "FSI, ground coverage, setbacks and open spaces (Regulation 41): these need the plot and "
    "road width",
    "room heights (Table No. 15): plan_json has no heights",
    "the 7.50 m limit from a source of light in Regulation 40(1)(a)",
    "inner courtyards (chowks) and ventilation shafts (Regulation 40(2)): not in plan_json",
    "balcony widths, parking, fire safety, lifts, plinth and the other regulations",
    "Vastu advice on land, slopes, colours, furniture and door counts",
)


def words(room_type: str) -> set[str]:
    """The words of a room type: 'Attached_Toilet' -> {'attached', 'toilet'}."""
    return {w for w in re.split(r"[_\-\s]+", room_type.strip().lower()) if w}


def room_kind(room_type: str) -> str:
    """habitable, kitchen, bath, wc, bath_wc, store, stairs, worship, open_air or other."""
    w = words(room_type)
    if room_type.strip().lower() in STAIR_TYPES or w & STAIR_TYPES:
        return "stairs"
    if "kitchen" in w:
        return "kitchen"
    bath, wc = bool(w & {"bath", "bathroom"}), "wc" in w
    if w & {"toilet", "washroom"} or (bath and wc):
        return "bath_wc"
    if wc:
        return "wc"
    if bath:
        return "bath"
    if w & STORE_WORDS:
        return "store"
    if w & WORSHIP_WORDS:
        return "worship"
    if w & OPEN_AIR_WORDS:
        return "open_air"
    if w & HABITABLE_WORDS:
        return "habitable"
    return "other"


def clear_width(geom: Any) -> float:
    """Diameter of the largest circle inside the shape (a rectangle's shorter side)."""
    parts = [p for p in getattr(geom, "geoms", [geom]) if not p.is_empty]
    return max((2 * maximum_inscribed_circle(p, CIRCLE_TOL_M).length for p in parts), default=0.0)


@dataclass(eq=False)  # rooms compare by identity; ids are unique
class Room:
    id: str
    type: str
    kind: str
    level: int
    shape: Polygon  # as drawn
    clear: Any  # inside the wall faces

    @property
    def name(self) -> str:
        return f"{self.type.strip()} '{self.id}'"

    @property
    def area(self) -> float:
        return self.clear.area

    @property
    def width(self) -> float:
        return clear_width(self.clear)


@dataclass
class Opening:
    id: str
    type: str
    width: float
    sill: float
    head: float
    rooms: list[Room] = field(default_factory=list)  # rooms on either side
    open_side: str | None = None  # N/E/S/W when one side is open space

    @property
    def height(self) -> float:
        return max(0.0, self.head - self.sill)

    @property
    def area(self) -> float:
        return self.width * self.height


@dataclass
class FloorGeom:
    level: int
    rooms: list[Room]
    openings: list[Opening]


def _compass(dx: float, dy: float) -> str:
    if abs(dy) >= abs(dx):
        return "N" if dy > 0 else "S"
    return "E" if dx > 0 else "W"


def build_floor(floor: dict) -> FloorGeom:
    walls = floor["walls"]
    by_id = {w["id"]: w for w in walls}
    solid = unary_union(
        [*(wall_rectangle(w, walls) for w in walls), *map(column_rectangle, floor["columns"])]
    )
    shapes = {r["id"]: Polygon(r["polygon"]) for r in floor["rooms"]}
    union = unary_union([*shapes.values(), solid])
    outline = unary_union([Polygon(p.exterior) for p in getattr(union, "geoms", [union])])
    rooms = [
        Room(
            r["id"],
            r["type"],
            room_kind(r["type"]),
            floor["level"],
            shapes[r["id"]],
            shapes[r["id"]].difference(solid),
        )
        for r in floor["rooms"]
    ]

    openings = []
    for op in floor["openings"]:
        w = by_id[op["wall"]]
        (x1, y1), (x2, y2) = w["from"], w["to"]
        length = math.dist((x1, y1), (x2, y2))
        ux, uy = (x2 - x1) / length, (y2 - y1) / length
        along = op["offset"] + op["width"] / 2
        cx, cy = x1 + ux * along, y1 + uy * along
        o = Opening(op["id"], op["type"], op["width"], op["sill"], op["head"])
        for s in (1, -1):
            nx, ny = -uy * s, ux * s
            reach = w["thickness"] / 2 + PROBE_M
            probe = Point(cx + nx * reach, cy + ny * reach)
            room = next((r for r in rooms if r.shape.contains(probe)), None)
            if room is not None:
                o.rooms.append(room)
            if (room is None and not outline.contains(probe)) or (
                room is not None and room.kind == "open_air"
            ):
                o.open_side = o.open_side or _compass(nx, ny)
        openings.append(o)
    return FloorGeom(floor["level"], rooms, openings)


def _windows(floor: FloorGeom, room: Room) -> list[Opening]:
    """Windows of a room that open to open space."""
    return [o for o in floor.openings if o.type == "window" and room in o.rooms and o.open_side]


def _ids(room: Room, openings: Iterable[Opening] = ()) -> list[str]:
    return [room.id, *(o.id for o in openings)]


# ---------------------------------------------------------------------------
# DCPR 2034


def kitchen_width_rule(habitable_rooms: int) -> str:
    """Table No. 14: Sr. No. 3 for a one-room kitchen tenement, else Sr. No. 2."""
    if habitable_rooms <= 1:
        return "dcpr-37-2-t14-kitchen-width-one-room"
    return "dcpr-37-2-t14-kitchen-width"


WET_SIZE_RULES = {
    "bath": "dcpr-37-2-t14-bathroom",
    "wc": "dcpr-37-2-t14-wc",
    "bath_wc": "dcpr-37-2-t14-bath-wc",
}


def check_sizes(floors: list[FloorGeom]) -> list[dict]:
    out = []
    habitable = sum(r.kind == "habitable" for f in floors for r in f.rooms)
    for room in (r for f in floors for r in f.rooms):
        if room.kind in ("habitable", "kitchen", "stairs"):
            rule_id = {
                "habitable": "dcpr-37-2-t14-habitable-width",
                "kitchen": kitchen_width_rule(habitable),
                "stairs": "dcpr-37-15-t16-internal-stair-width",
            }[room.kind]
            need, width = RULES[rule_id].limit("min_width_m"), room.width
            if width < need - EPS:
                what = {"habitable": "a habitable room", "kitchen": "this kitchen"}.get(
                    room.kind, "an internal staircase"
                )
                out.append(
                    cite(
                        rule_id,
                        "blocking",
                        f"{room.name} is {width:.2f} m wide inside its walls; "
                        f"{what} must be at least {need:.2f} m wide.",
                        [room.id],
                    )
                )
        elif room.kind in WET_KINDS:
            rule = RULES[WET_SIZE_RULES[room.kind]]
            area, width = room.area, room.width
            short = []
            if area < rule.limit("min_area_m2") - EPS:
                short.append(f"{area:.2f} m² (at least {rule.limit('min_area_m2'):.2f} m²)")
            if width < rule.limit("min_width_m") - EPS:
                short.append(f"{width:.2f} m wide (at least {rule.limit('min_width_m'):.2f} m)")
            if short:
                note = ""
                if room.kind == "bath_wc" and "toilet" in words(room.type):
                    wc = RULES["dcpr-37-2-t14-wc"]
                    note = (
                        " It is taken to be a combined bathroom and WC; a WC alone needs "
                        f"{wc.limit('min_area_m2'):.2f} m² and {wc.limit('min_width_m'):.2f} m."
                    )
                out.append(
                    cite(
                        rule.id,
                        "blocking",
                        f"{room.name} is {' and '.join(short)} inside its walls.{note}",
                        [room.id],
                    )
                )
    return out


def check_light_and_air(floor: FloorGeom) -> list[dict]:
    out = []
    light = RULES["dcpr-40-1-a-habitable-light"]
    opening = RULES["dcpr-40-1-b-min-opening"]
    for room in floor.rooms:
        wins = _windows(floor, room)
        biggest = max((o.area for o in wins), default=0.0)
        if room.kind == "habitable":
            need = room.area / light.limit("floor_area_divisor")
            have = sum(o.area for o in wins)
            if have < need - EPS:
                out.append(
                    cite(
                        light.id,
                        "blocking",
                        f"{room.name} has {have:.2f} m² of windows to open air for "
                        f"{room.area:.2f} m² of floor; one-sixth of the floor, {need:.2f} m², "
                        "is needed (doors and windows to other rooms do not count).",
                        _ids(room, wins),
                    )
                )
            if wins and biggest < opening.limit("habitable_min_area_m2") - EPS:
                out.append(
                    cite(
                        opening.id,
                        "blocking",
                        f"The largest window of {room.name} is {biggest:.2f} m²; a habitable "
                        f"room needs an opening of at least "
                        f"{opening.limit('habitable_min_area_m2'):.2f} m².",
                        _ids(room, wins),
                    )
                )
        elif room.kind == "kitchen":
            rule = RULES["dcpr-37-2-iv-c-kitchen-window"]
            if biggest < rule.limit("min_window_area_m2") - EPS:
                out.append(
                    cite(
                        rule.id,
                        "warning",
                        f"{room.name} has no window of at least "
                        f"{rule.limit('min_window_area_m2'):.2f} m² to open air (largest "
                        f"{biggest:.2f} m²). An inner courtyard also counts, but plan_json "
                        "cannot show one.",
                        _ids(room, wins),
                    )
                )
        elif room.kind in WET_KINDS:
            rule = RULES["dcpr-37-3-ii-a-bath-wc-ventilation"]
            ok = any(
                o.area >= rule.limit("min_opening_area_m2") - EPS
                or o.width >= rule.limit("min_opening_width_m") - EPS
                for o in wins
            )
            if not ok:
                out.append(
                    cite(
                        rule.id,
                        "warning",
                        f"{room.name} has no window or ventilator to open air. It needs a wall "
                        "on an open space or a ventilation shaft (Regulation 40(2)) with an "
                        f"opening of at least {rule.limit('min_opening_area_m2'):.2f} m² or "
                        f"{rule.limit('min_opening_width_m'):.2f} m wide; plan_json cannot "
                        "show shafts.",
                        _ids(room, wins),
                    )
                )
        elif room.kind == "store":
            area, side = opening.limit("store_min_area_m2"), opening.limit("store_min_dimension_m")
            ok = any(o.area >= area - EPS and min(o.width, o.height) >= side - EPS for o in wins)
            if not ok:
                out.append(
                    cite(
                        opening.id,
                        "warning",
                        f"{room.name} has no opening of {area:.2f} m² with one side of "
                        f"{side:.2f} m to open air. A ventilation shaft (Regulation 40(2)) also "
                        "works, but plan_json cannot show one.",
                        _ids(room, wins),
                    )
                )
    return out


def check_doors(floor: FloorGeom) -> list[dict]:
    out = []
    width_rule = RULES["dcpr-37-14-i-door-width"]
    height_rule = RULES["dcpr-37-14-ii-door-height"]
    for o in (o for o in floor.openings if o.type == "door"):
        ids = [o.id, *(r.id for r in o.rooms)]
        small_ok = any(r.kind in WET_KINDS or r.kind == "store" for r in o.rooms)
        need = width_rule.limit("min_width_bath_wc_store_m" if small_ok else "min_width_m")
        if o.width < need - EPS:
            small = width_rule.limit("min_width_bath_wc_store_m")
            note = (
                ""
                if small_ok
                else f" ({small:.2f} m is allowed only for bathrooms, WCs and stores)"
            )
            out.append(
                cite(
                    width_rule.id,
                    "blocking",
                    f"Door '{o.id}' is {o.width:.2f} m wide; it must be at least {need:.2f} m"
                    f"{note}.",
                    ids,
                )
            )
        need_h = height_rule.limit("min_height_m")
        if o.height < need_h - EPS:
            out.append(
                cite(
                    height_rule.id,
                    "blocking",
                    f"Door '{o.id}' is {o.height:.2f} m high; a doorway must be at least "
                    f"{need_h:.2f} m high.",
                    ids,
                )
            )
    return out


def _over(upper: Iterable[Room], lower: Iterable[Room]) -> list[tuple[Room, Room, float]]:
    pairs = []
    for a in upper:
        for b in lower:
            overlap = a.clear.intersection(b.clear).area
            if overlap >= STACK_MIN_M2:
                pairs.append((a, b, overlap))
    return pairs


def check_stacking(floors: list[FloorGeom]) -> list[dict]:
    """DCPR: no bathroom or WC over a kitchen. Vastu: no toilet above or below worship."""
    out = []
    by_level = {f.level: f for f in floors}
    for f in floors:
        below = by_level.get(f.level - 1)
        if below is None:
            continue
        wet = [r for r in f.rooms if r.kind in WET_KINDS]
        kitchens = [r for r in below.rooms if r.kind == "kitchen"]
        for a, b, area in _over(wet, kitchens):
            out.append(
                cite(
                    "dcpr-37-3-ii-b-wc-over-kitchen",
                    "blocking",
                    f"{a.name} on floor {f.level} is over {b.name} on floor {below.level} "
                    f"({area:.2f} m² overlap); a bathroom or WC may never be over a kitchen.",
                    [a.id, b.id],
                )
            )
        worship_below = [r for r in below.rooms if r.kind == "worship"]
        for a, b, area in _over(wet, worship_below):
            out.append(_stack_finding(a, b, area, "above"))
        worship = [r for r in f.rooms if r.kind == "worship"]
        wet_below = [r for r in below.rooms if r.kind in WET_KINDS]
        for a, b, area in _over(worship, wet_below):
            out.append(_stack_finding(b, a, area, "below"))
    return out


def _stack_finding(toilet: Room, worship: Room, area: float, where: str) -> dict:
    return cite(
        "vastu-toilet-worship-stack",
        "warning",
        f"{toilet.name} on floor {toilet.level} is {where} {worship.name} on floor "
        f"{worship.level} ({area:.2f} m² overlap); the guide says a toilet should never be "
        "above or below the place of worship.",
        [toilet.id, worship.id],
    )


# ---------------------------------------------------------------------------
# Vastu


@dataclass
class Grid:
    """The house's bounding box split 3 x 3 into compass zones (+y is north)."""

    minx: float
    miny: float
    maxx: float
    maxy: float

    def zone(self, x: float, y: float) -> str:
        def third(v: float, lo: float, hi: float) -> int:
            return min(2, max(0, int(3 * (v - lo) / (hi - lo)))) if hi > lo else 1

        col = third(x, self.minx, self.maxx)
        row = third(y, self.miny, self.maxy)
        return (("SW", "S", "SE"), ("W", "C", "E"), ("NW", "N", "NE"))[row][col]


def house_grid(floors: list[FloorGeom]) -> Grid | None:
    shapes = [r.shape for f in floors for r in f.rooms]
    if not shapes:
        return None
    return Grid(*unary_union(shapes).bounds)


def _zone_list(zones: Iterable[str]) -> str:
    names = [ZONE_NAMES[z] for z in zones]
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " or " + names[-1]


def _zone_finding(rule_id: str, room: Room, zone: str, subject: str) -> dict | None:
    zones = RULES[rule_id].zones
    where = f"{room.name} is in the {ZONE_NAMES[zone]} part of the house"
    if zone in zones.get("warn", ()):
        return cite(
            rule_id, "warning", f"{where}; the guide advises against {subject} there.", [room.id]
        )
    preferred = [*zones.get("best", ()), *zones.get("ok", ())]
    if "best" in zones and zone not in preferred:
        best = _zone_list(zones["best"])
        also = f" (or {_zone_list(zones['ok'])})" if zones.get("ok") else ""
        return cite(
            rule_id, "info", f"{where}; the guide prefers {subject} in the {best}{also}.", [room.id]
        )
    return None


ZONE_RULES = {
    "kitchen": ("vastu-kitchen-zone", "a kitchen"),
    "worship": ("vastu-worship-zone", "a worship room"),
    "stairs": ("vastu-stairs-zone", "stairs"),
    "bath": ("vastu-bathroom-zone", "a bathroom or toilet"),
    "wc": ("vastu-bathroom-zone", "a bathroom or toilet"),
    "bath_wc": ("vastu-bathroom-zone", "a bathroom or toilet"),
}


def check_vastu(floors: list[FloorGeom]) -> list[dict]:
    grid = house_grid(floors)
    if grid is None:
        return []
    out: list[dict | None] = []
    storeys = len(floors)
    for f in floors:
        for room in f.rooms:
            c = room.shape.centroid
            zone = grid.zone(c.x, c.y)
            if room.kind in ZONE_RULES:
                rule_id, subject = ZONE_RULES[room.kind]
                out.append(_zone_finding(rule_id, room, zone, subject))
            w = words(room.type)
            if room.kind == "habitable" and w & {"bedroom", "bed"}:
                out.append(_zone_finding("vastu-bedroom-northeast", room, zone, "a bedroom"))
                if "master" in w:
                    out.append(_master_bedroom(room, zone, storeys))
            if room.kind == "worship" and room.level > 0:
                out.append(
                    cite(
                        "vastu-worship-ground-floor",
                        "warning",
                        f"{room.name} is on floor {room.level}; the guide says the place of "
                        "worship should be on the ground floor.",
                        [room.id],
                    )
                )
        out.extend(_kitchen_next_to_toilet(f))
        if f.level == 0:
            out.extend(_entrance(o) for o in main_doors(f))
    return [x for x in out if x is not None]


def main_doors(floor: FloorGeom) -> list[Opening]:
    """The widest doors from open air, a porch or a verandah: the guide's main door is larger
    than the other doors entering the house."""
    entrances = [o for o in floor.openings if o.type == "door" and o.open_side]
    widest = max((o.width for o in entrances), default=0.0)
    return [o for o in entrances if o.width >= widest - EPS]


def _master_bedroom(room: Room, zone: str, storeys: int) -> dict | None:
    rule_id = "vastu-master-bedroom"
    ok = RULES[rule_id].zones["ok"]
    if storeys > 1 and room.level == 0:
        return cite(
            rule_id,
            "info",
            f"{room.name} is on the ground floor of a house with an upper floor; the guide "
            "prefers the master bedroom on the upper floor, in the southwest.",
            [room.id],
        )
    if zone not in ok:
        return cite(
            rule_id,
            "info",
            f"{room.name} is in the {ZONE_NAMES[zone]} part of the house; the guide prefers the "
            f"main bedroom in the {_zone_list(ok)}.",
            [room.id],
        )
    return None


def _kitchen_next_to_toilet(floor: FloorGeom) -> list[dict]:
    out = []
    for k in (r for r in floor.rooms if r.kind == "kitchen"):
        near = k.shape.buffer(NEXT_TO_GAP_M, join_style="mitre")
        for t in (r for r in floor.rooms if r.kind in WET_KINDS):
            if near.intersection(t.shape.boundary).length >= NEXT_TO_M:
                out.append(
                    cite(
                        "vastu-kitchen-toilet",
                        "warning",
                        f"{k.name} shares a wall with {t.name}; the guide says a kitchen should "
                        "not be next to a toilet.",
                        [k.id, t.id],
                    )
                )
    return out


def _entrance(door: Opening) -> dict | None:
    rule = RULES["vastu-main-door-side"]
    side = door.open_side or ""
    if side in rule.zones.get("warn", ()):
        return cite(
            rule.id,
            "warning",
            f"Entrance door '{door.id}' is on the {ZONE_NAMES[side]} side; the guide advises "
            "against a main entrance on the south.",
            [door.id],
        )
    return None


# ---------------------------------------------------------------------------


def check(plan: Any) -> list[dict[str, Any]]:
    """Validate the plan, then return its findings: blocking first, then warning, then info."""
    result = validate_plan(plan)
    if not result.ok:
        raise InvalidPlan(result.errors)
    floors = [build_floor(f) for f in sorted(plan["floors"], key=lambda f: f["level"])]
    findings = [*check_sizes(floors)]
    for f in floors:
        findings += check_light_and_air(f)
        findings += check_doors(f)
    findings += check_stacking(floors)
    findings += check_vastu(floors)
    order = {s: i for i, s in enumerate(SEVERITIES)}
    return sorted(findings, key=lambda x: order[x["severity"]])


def rules_checked() -> list[dict[str, str]]:
    """Every rule the checks apply, with its citation, for the response and the UI."""
    return [
        {"id": r.id, "rule_source": r.source.short, "clause": r.citation} for r in RULES.values()
    ]
