"""plan_json validator (F1.1).

Every write of a design goes through ``validate_plan``. A plan is valid when it has no errors.

Checks, in order:
0. Every number is finite (no NaN or Infinity) and within ``COORD_LIMIT_M``, and the plan is
   within the size limits below. Plans come from an LLM or a user, so they are untrusted;
   the limits keep the geometry work bounded. A failure here stops validation.
1. JSON Schema (contracts/plan.schema.json). If this fails, the semantic checks are skipped,
   because they assume the documented shape.
2. Ids are unique across the whole plan (findings and deviations point at element ids), and
   floor levels run 0, 1, 2... with no gaps or repeats.
3. Geometry per element: walls have length, columns have a positive size, room polygons are
   simple (not self-intersecting) and have area.
4. Openings: the wall exists on the same floor, the opening fits inside the wall, sill < head,
   and openings on one wall do not overlap.
5. Rooms on the same floor do not overlap (sharing an edge is fine).
6. Every room is reachable from outside the house.

Geometry conventions (the plan_json shape says nothing about these, so they are fixed here):
- Units are metres; x/y are plan coordinates.
- An opening's ``offset`` is the distance from the wall's ``from`` point to the near edge of
  the opening, measured along the wall; it spans ``[offset, offset + width]``.
- Room polygons may be drawn to wall centre lines or to inner wall faces; both work.

Reachability model:
- Nodes are rooms plus "outside".
- The floor's footprint is the union of its rooms and walls with interior holes filled in.
  Anything inside the footprint that is not a room is unmodelled space, not outside.
- A door joins the spaces on either side of it. Each side is found by probing a point just
  past the wall face. A probe in a room is that room; a probe outside the footprint is
  outside; a probe in unmodelled space is an error (a room is missing).
- Two rooms on the same floor that share at least ``MIN_PASSAGE_M`` of edge with no wall on
  it are joined (open plan, for example living and dining). Edges within ``SNAP_TOL_M``
  count as shared, so float noise does not split rooms apart.
- A room edge that is not walled and not shared with another room either faces outside
  (a warning, and on the ground floor a way in) or faces unmodelled space (an error).
- Outside connects only on the ground floor (level 0); an upper-floor door or open edge to
  outside is a balcony, not an entrance.
- Stair rooms (``type`` in ``STAIR_TYPES``, case and surrounding spaces ignored) on
  consecutive floors join when their polygons overlap in plan.
"""

from __future__ import annotations

import json
import math
import sys
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union

SCHEMA_PATH = Path(__file__).resolve().parents[2] / "contracts" / "plan.schema.json"

LEN_EPS = 1e-6  # metres: tolerance for lengths and ranges
AREA_EPS = 1e-4  # m^2: overlap smaller than 1 cm^2 is drawing noise
MIN_PASSAGE_M = 0.6  # narrowest unwalled gap that counts as a way through
PROBE_MARGIN_M = 0.05  # how far past the wall face a door probe lands
SNAP_TOL_M = 0.01  # room edges closer than 1 cm count as the same edge
STAIR_TYPES = frozenset({"stairs", "staircase", "stair"})
OUTSIDE = "__outside__"

# Size limits for untrusted plans. A real G+2 house is far below all of them.
COORD_LIMIT_M = 1000.0
MAX_FLOORS = 10
MAX_PER_FLOOR = {"rooms": 100, "walls": 500, "openings": 500, "columns": 500}
MAX_POLYGON_POINTS = 200


@dataclass(frozen=True)
class Issue:
    code: str
    message: str
    element_ids: tuple[str, ...] = ()
    level: int | None = None


@dataclass
class ValidationResult:
    errors: list[Issue] = field(default_factory=list)
    warnings: list[Issue] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors

    def codes(self) -> list[str]:
        return [i.code for i in self.errors]


@cache
def _schema_validator(path: Path = SCHEMA_PATH) -> Draft202012Validator:
    schema = json.loads(path.read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


def validate_plan(plan: Any) -> ValidationResult:
    """Validate a plan_json document. Never raises on bad input; returns the issues."""
    result = ValidationResult()

    bad_number = _first_bad_number(plan)
    if bad_number is not None:
        result.errors.append(Issue("bad_number", bad_number))
        return result

    schema_errors = sorted(_schema_validator().iter_errors(plan), key=lambda e: list(e.path))
    for err in schema_errors:
        where = "/".join(str(p) for p in err.path) or "<root>"
        result.errors.append(Issue("schema", f"{where}: {err.message}"))
    if schema_errors:
        return result

    too_large = _size_problem(plan)
    if too_large is not None:
        result.errors.append(Issue("plan_too_large", too_large))
        return result

    _check_ids_and_levels(plan, result)

    floors = sorted(plan["floors"], key=lambda f: f["level"])
    floor_rooms: dict[int, dict[str, Polygon]] = {}
    graph: dict[str, set[str]] = {OUTSIDE: set()}

    for floor in floors:
        level = floor["level"]
        walls = _check_walls(floor, result)
        _check_columns(floor, result)
        rooms = _check_rooms(floor, result)
        floor_rooms[level] = rooms
        for rid in rooms:
            graph.setdefault(rid, set())
        doors = _check_openings(floor, walls, result)
        _check_overlaps(level, rooms, result)
        cover = _wall_cover(floor)
        footprint = _footprint(rooms, cover)
        _connect_doors(level, doors, walls, rooms, footprint, graph, result)
        _connect_open_edges(level, rooms, cover, footprint, graph, result)

    _connect_stairs(floors, floor_rooms, graph)
    _check_reachability(floor_rooms, graph, result)
    return result


# ---------------------------------------------------------------------------
# untrusted-input guards


def _first_bad_number(value: Any, path: str = "") -> str | None:
    """Describe the first NaN, Infinity or out-of-range number, or return None."""
    stack: list[tuple[Any, str]] = [(value, path)]
    while stack:
        item, where = stack.pop()
        if isinstance(item, bool):
            continue
        if isinstance(item, int | float):
            if not math.isfinite(item):
                return f"{where or '<root>'}: {item} is not a finite number"
            if abs(item) > COORD_LIMIT_M:
                return f"{where or '<root>'}: {item} is outside +/-{COORD_LIMIT_M:g}"
        elif isinstance(item, dict):
            stack.extend((v, f"{where}/{k}") for k, v in item.items())
        elif isinstance(item, list):
            stack.extend((v, f"{where}/{i}") for i, v in enumerate(item))
    return None


def _size_problem(plan: dict) -> str | None:
    if len(plan["floors"]) > MAX_FLOORS:
        return f"{len(plan['floors'])} floors; the limit is {MAX_FLOORS}"
    for floor in plan["floors"]:
        for kind, limit in MAX_PER_FLOOR.items():
            if len(floor[kind]) > limit:
                return f"floor {floor['level']} has {len(floor[kind])} {kind}; the limit is {limit}"
        for room in floor["rooms"]:
            if len(room["polygon"]) > MAX_POLYGON_POINTS:
                return (
                    f"room '{room['id']}' has {len(room['polygon'])} points; "
                    f"the limit is {MAX_POLYGON_POINTS}"
                )
    return None


# ---------------------------------------------------------------------------
# checks


def _check_ids_and_levels(plan: dict, result: ValidationResult) -> None:
    seen: dict[str, str] = {}
    for floor in plan["floors"]:
        for kind in ("rooms", "walls", "openings", "columns"):
            for el in floor[kind]:
                if el["id"] in seen:
                    result.errors.append(
                        Issue(
                            "duplicate_id",
                            f"id '{el['id']}' is used by a {seen[el['id']]} and a {kind[:-1]}",
                            (el["id"],),
                            floor["level"],
                        )
                    )
                else:
                    seen[el["id"]] = kind[:-1]
    levels = [f["level"] for f in plan["floors"]]
    for lvl in sorted({x for x in levels if levels.count(x) > 1}):
        result.errors.append(Issue("duplicate_level", f"floor level {lvl} appears twice", (), lvl))
    distinct = sorted(set(levels))
    if distinct != list(range(len(distinct))):
        result.errors.append(
            Issue(
                "level_gap",
                f"floor levels must run 0, 1, 2... with no gaps; got {distinct}",
            )
        )


def _check_walls(floor: dict, result: ValidationResult) -> dict[str, dict]:
    walls: dict[str, dict] = {}
    for w in floor["walls"]:
        length = math.dist(w["from"], w["to"])
        if length <= LEN_EPS:
            result.errors.append(
                Issue(
                    "wall_zero_length",
                    f"wall '{w['id']}' has no length",
                    (w["id"],),
                    floor["level"],
                )
            )
            continue
        walls[w["id"]] = {**w, "length": length}
    return walls


def _check_columns(floor: dict, result: ValidationResult) -> None:
    for c in floor["columns"]:
        if c["size"][0] <= 0 or c["size"][1] <= 0:
            result.errors.append(
                Issue(
                    "column_bad_size",
                    f"column '{c['id']}' size {c['size']} must be positive",
                    (c["id"],),
                    floor["level"],
                )
            )


def _check_rooms(floor: dict, result: ValidationResult) -> dict[str, Polygon]:
    rooms: dict[str, Polygon] = {}
    for r in floor["rooms"]:
        poly = Polygon(r["polygon"])
        if not poly.is_valid:
            result.errors.append(
                Issue(
                    "room_polygon_invalid",
                    f"room '{r['id']}' polygon is self-intersecting or degenerate",
                    (r["id"],),
                    floor["level"],
                )
            )
            continue
        if poly.area <= AREA_EPS:
            result.errors.append(
                Issue("room_no_area", f"room '{r['id']}' has no area", (r["id"],), floor["level"])
            )
            continue
        rooms[r["id"]] = poly
    return rooms


def _check_openings(floor: dict, walls: dict[str, dict], result: ValidationResult) -> list[dict]:
    """Returns the doors that passed every check, for reachability."""
    level = floor["level"]
    good_doors: list[dict] = []
    spans: dict[str, list[tuple[float, float, str]]] = {}
    for o in floor["openings"]:
        oid = o["id"]
        wall = walls.get(o["wall"])
        if wall is None:
            result.errors.append(
                Issue(
                    "opening_wall_missing",
                    f"opening '{oid}' is on wall '{o['wall']}', which is not a valid wall "
                    f"on floor {level}",
                    (oid, o["wall"]),
                    level,
                )
            )
            continue
        ok = True
        end = o["offset"] + o["width"]
        if end > wall["length"] + LEN_EPS:
            result.errors.append(
                Issue(
                    "opening_outside_wall",
                    f"opening '{oid}' spans {o['offset']:.3f}-{end:.3f} m but wall "
                    f"'{wall['id']}' is {wall['length']:.3f} m long",
                    (oid, wall["id"]),
                    level,
                )
            )
            ok = False
        if o["sill"] >= o["head"]:
            result.errors.append(
                Issue(
                    "opening_sill_above_head",
                    f"opening '{oid}' sill {o['sill']} m is not below head {o['head']} m",
                    (oid,),
                    level,
                )
            )
            ok = False
        for start, stop, other in spans.get(wall["id"], []):
            if o["offset"] < stop - LEN_EPS and start < end - LEN_EPS:
                result.errors.append(
                    Issue(
                        "openings_overlap",
                        f"openings '{other}' and '{oid}' overlap on wall '{wall['id']}'",
                        (other, oid),
                        level,
                    )
                )
                ok = False
        spans.setdefault(wall["id"], []).append((o["offset"], end, oid))
        if ok and o["type"] == "door":
            good_doors.append(o)
    return good_doors


def _check_overlaps(level: int, rooms: dict[str, Polygon], result: ValidationResult) -> None:
    ids = list(rooms)
    for i, a in enumerate(ids):
        for b in ids[i + 1 :]:
            area = rooms[a].intersection(rooms[b]).area
            if area > AREA_EPS:
                result.errors.append(
                    Issue(
                        "rooms_overlap",
                        f"rooms '{a}' and '{b}' overlap by {area:.3f} m^2",
                        (a, b),
                        level,
                    )
                )


def _check_reachability(
    floor_rooms: dict[int, dict[str, Polygon]], graph: dict[str, set[str]], result: ValidationResult
) -> None:
    all_rooms = {rid: lvl for lvl, rooms in floor_rooms.items() for rid in rooms}
    if not all_rooms:
        return
    if not graph[OUTSIDE]:
        result.errors.append(
            Issue(
                "no_entrance",
                "no door or open edge leads from outside into a room on the lowest floor",
                (),
                min(floor_rooms),
            )
        )
        return
    reached = {OUTSIDE}
    stack = [OUTSIDE]
    while stack:
        for nxt in graph[stack.pop()]:
            if nxt not in reached:
                reached.add(nxt)
                stack.append(nxt)
    for rid, lvl in all_rooms.items():
        if rid not in reached:
            result.errors.append(
                Issue(
                    "room_unreachable",
                    f"room '{rid}' cannot be reached from the entrance",
                    (rid,),
                    lvl,
                )
            )


# ---------------------------------------------------------------------------
# connections


def _link(graph: dict[str, set[str]], a: str, b: str) -> None:
    graph.setdefault(a, set()).add(b)
    graph.setdefault(b, set()).add(a)


def _room_at(pt: Point, rooms: dict[str, Polygon]) -> str | None:
    for rid, poly in rooms.items():
        if poly.contains(pt):
            return rid
    return None


def _wall_cover(floor: dict) -> Any:
    """The area covered by the floor's walls, or None when it has no walls."""
    lines = [
        LineString([w["from"], w["to"]]).buffer(w["thickness"] / 2 + 1e-3)
        for w in floor["walls"]
        if math.dist(w["from"], w["to"]) > LEN_EPS
    ]
    return unary_union(lines) if lines else None


def _footprint(rooms: dict[str, Polygon], cover: Any) -> Any:
    """Rooms plus walls, with interior holes filled: everything that is not outside."""
    parts = list(rooms.values()) + ([cover] if cover is not None else [])
    if not parts:
        return Polygon()
    union = unary_union(parts)
    polys = list(union.geoms) if hasattr(union, "geoms") else [union]
    return unary_union(
        [Polygon(p.exterior) for p in polys if isinstance(p, Polygon) and not p.is_empty]
    )


def _connect_doors(
    level: int,
    doors: list[dict],
    walls: dict[str, dict],
    rooms: dict[str, Polygon],
    footprint: Any,
    graph: dict[str, set[str]],
    result: ValidationResult,
) -> None:
    for d in doors:
        w = walls[d["wall"]]
        (x0, y0), (x1, y1) = w["from"], w["to"]
        ux, uy = (x1 - x0) / w["length"], (y1 - y0) / w["length"]
        along = d["offset"] + d["width"] / 2
        cx, cy = x0 + ux * along, y0 + uy * along
        reach = w["thickness"] / 2 + PROBE_MARGIN_M
        nx, ny = -uy, ux
        probes = [Point(cx + nx * reach, cy + ny * reach), Point(cx - nx * reach, cy - ny * reach)]
        sides: list[str | None] = []
        for pt in probes:
            rid = _room_at(pt, rooms)
            if rid is None and not footprint.contains(pt):
                rid = OUTSIDE
            sides.append(rid)
        a, b = sides
        if a is None or b is None:
            result.errors.append(
                Issue(
                    "door_to_unmodelled_space",
                    f"door '{d['id']}' opens into space inside the house that is not a room "
                    f"(a room is missing or mis-drawn)",
                    (d["id"],),
                    level,
                )
            )
        elif a == OUTSIDE and b == OUTSIDE:
            result.errors.append(
                Issue(
                    "door_not_in_room",
                    f"door '{d['id']}' has no room on either side",
                    (d["id"],),
                    level,
                )
            )
        elif a == b:
            result.warnings.append(
                Issue(
                    "door_inside_room",
                    f"door '{d['id']}' has room '{a}' on both sides",
                    (d["id"], a),
                    level,
                )
            )
        elif OUTSIDE not in (a, b) or level == 0:
            _link(graph, a, b)


def _connect_open_edges(
    level: int,
    rooms: dict[str, Polygon],
    cover: Any,
    footprint: Any,
    graph: dict[str, set[str]],
    result: ValidationResult,
) -> None:
    def unwalled(geom: Any) -> Any:
        return geom.difference(cover) if cover is not None else geom

    ids = list(rooms)
    near = {rid: rooms[rid].buffer(SNAP_TOL_M) for rid in ids}

    # Open-plan connections: the part of a's edge that lies on b's edge, minus walls.
    for i, a in enumerate(ids):
        for b in ids[i + 1 :]:
            if not near[a].intersects(rooms[b]):
                continue
            shared = rooms[a].boundary.intersection(near[b])
            if shared.length >= MIN_PASSAGE_M and unwalled(shared).length >= MIN_PASSAGE_M:
                _link(graph, a, b)

    # Edges that are neither walled nor shared face outside or unmodelled space.
    for rid in ids:
        edge = unwalled(rooms[rid].boundary)
        others = [near[o] for o in ids if o != rid and near[o].intersects(rooms[rid])]
        if others:
            edge = edge.difference(unary_union(others))
        if edge.length < MIN_PASSAGE_M:
            continue
        band = edge.buffer(PROBE_MARGIN_M, cap_style="flat")
        facing_out = band.difference(footprint).area / PROBE_MARGIN_M
        facing_in = edge.length - facing_out
        if facing_out >= MIN_PASSAGE_M:
            result.warnings.append(
                Issue(
                    "open_exterior_edge",
                    f"room '{rid}' has {facing_out:.2f} m of edge with no wall to the outside",
                    (rid,),
                    level,
                )
            )
            if level == 0:
                _link(graph, OUTSIDE, rid)
        if facing_in >= MIN_PASSAGE_M:
            result.errors.append(
                Issue(
                    "open_edge_to_unmodelled_space",
                    f"room '{rid}' has {facing_in:.2f} m of unwalled edge facing space inside "
                    f"the house that is not a room",
                    (rid,),
                    level,
                )
            )


def _connect_stairs(
    floors: list[dict], floor_rooms: dict[int, dict[str, Polygon]], graph: dict[str, set[str]]
) -> None:
    stair_ids = {
        f["level"]: [r["id"] for r in f["rooms"] if r["type"].strip().lower() in STAIR_TYPES]
        for f in floors
    }
    levels = [f["level"] for f in floors]
    for lower, upper in zip(levels, levels[1:], strict=False):
        if upper - lower != 1:
            continue  # reported as level_gap
        for a in stair_ids[lower]:
            for b in stair_ids[upper]:
                pa, pb = floor_rooms[lower].get(a), floor_rooms[upper].get(b)
                if pa is not None and pb is not None and pa.intersection(pb).area > AREA_EPS:
                    _link(graph, a, b)


# ---------------------------------------------------------------------------
# CLI: python -m agents.common.plan_validator plan.json [...]


def _reject(token: str) -> float:
    raise ValueError(f"{token} is not allowed in plan_json")


def main(argv: list[str]) -> int:
    if not argv:
        print("usage: python -m agents.common.plan_validator PLAN.json [...]")
        return 2
    failed = False
    for name in argv:
        try:
            data = json.loads(Path(name).read_text(encoding="utf-8"), parse_constant=_reject)
        except (OSError, ValueError) as exc:
            print(f"FAIL  {name}\n  error    [unreadable] {exc}")
            failed = True
            continue
        res = validate_plan(data)
        print(f"{'ok  ' if res.ok else 'FAIL'}  {name}")
        for issue in res.errors:
            print(f"  error    [{issue.code}] {issue.message}")
        for issue in res.warnings:
            print(f"  warning  [{issue.code}] {issue.message}")
        failed |= not res.ok
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
