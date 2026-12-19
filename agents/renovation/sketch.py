"""Hand-measured sketch of an existing home -> draft plan_json (PRD F9.1).

The owner measures each room (clear width x depth, in metres) and says which row it sits in,
front (row 0, the entrance side) to back; rooms in a row are listed left to right. The draft
lays the rooms out on that grid, draws a wall on every room edge (230 mm on the outside,
115 mm between rooms), puts a door where two rooms share enough wall to reach every room from
the entrance, and one window on an outside wall of each room that has one.

It is a starting point, not a survey: the owner checks it and fixes it in the plan editor.
Every draft is checked with ``agents.common.plan_validator.validate_plan`` and returned with the
validator's errors and warnings next to the sketch's own.

Sketch shape::

    {"rooms": [{"name": "Living room", "type": "living", "width_m": 4.5, "depth_m": 3.6,
                "row": 0}, ...],
     "entrance"?: "Living room"}
"""

from __future__ import annotations

import re
from collections import deque
from dataclasses import dataclass, field
from typing import Any

from shapely.geometry import Point, Polygon
from shapely.ops import unary_union

from agents.common.plan_validator import validate_plan

MAX_ROOMS = 30
MAX_ROWS = 10
MIN_SIDE_M = 1.0
MAX_SIDE_M = 15.0
MAX_NAME_CHARS = 60
EXTERNAL_WALL_M = 0.23
INTERNAL_WALL_M = 0.115
DOOR_M = 0.9
WET_DOOR_M = 0.75
ENTRANCE_DOOR_M = 1.0
DOOR_HEAD_M = 2.1
WINDOW_M = 1.2
VENT_M = 0.6
CLEAR_M = 0.15  # wall kept on each side of a door or window
PROBE_M = 0.05
EPS = 1e-6
WET_TYPES = frozenset({"toilet", "bathroom", "bath", "wc", "utility", "wash"})
NO_WINDOW_TYPES = frozenset({"stairs", "staircase", "stair", "passage", "corridor", "store"})
TYPE_RE = re.compile(r"^[a-z][a-z_]{0,29}$")


class BadSketch(ValueError):
    """The sketch is missing a field or has a value out of range."""


@dataclass(frozen=True)
class SketchRoom:
    name: str
    type: str
    width: float
    depth: float
    row: int


@dataclass
class _Piece:
    """A stretch of room edge between two breakpoints, with what lies on each side."""

    horizontal: bool
    coord: float  # y of a horizontal line, x of a vertical one
    a: float
    b: float
    sides: tuple[str | None, str | None]  # room id or None (minus side, plus side)
    outside: tuple[bool, bool] = (False, False)  # side is outside the house


@dataclass
class _Wall:
    id: str
    horizontal: bool
    coord: float
    a: float
    b: float
    thickness: float
    pieces: list[_Piece] = field(default_factory=list)


def _num(value: Any, what: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise BadSketch(f"{what} must be a number")
    number = float(value)
    if not MIN_SIDE_M <= number <= MAX_SIDE_M:
        raise BadSketch(f"{what} must be {MIN_SIDE_M} to {MAX_SIDE_M} m")
    return round(number, 3)


def parse_sketch(raw: Any) -> tuple[list[SketchRoom], str]:
    """Check the owner's sketch. Returns the rooms and the entrance room's name."""
    if not isinstance(raw, dict) or not isinstance(raw.get("rooms"), list):
        raise BadSketch("sketch.rooms must be a list")
    rooms_raw = raw["rooms"]
    if not 1 <= len(rooms_raw) <= MAX_ROOMS:
        raise BadSketch(f"sketch.rooms must have 1 to {MAX_ROOMS} rooms")
    rooms: list[SketchRoom] = []
    names: set[str] = set()
    for i, r in enumerate(rooms_raw):
        where = f"sketch.rooms[{i}]"
        if not isinstance(r, dict):
            raise BadSketch(f"{where} must be an object")
        name = r.get("name")
        if not isinstance(name, str) or not name.strip() or len(name) > MAX_NAME_CHARS:
            raise BadSketch(f"{where}.name must be 1 to {MAX_NAME_CHARS} characters")
        name = name.strip()
        if name.lower() in names:
            raise BadSketch(f"{where}.name '{name}' is used twice")
        names.add(name.lower())
        rtype = r.get("type")
        if not isinstance(rtype, str) or not TYPE_RE.match(rtype.strip().lower()):
            raise BadSketch(f"{where}.type must be a word such as living, bedroom or toilet")
        row = r.get("row", 0)
        if isinstance(row, bool) or not isinstance(row, int) or not 0 <= row < MAX_ROWS:
            raise BadSketch(f"{where}.row must be a whole number from 0 to {MAX_ROWS - 1}")
        rooms.append(
            SketchRoom(
                name=name,
                type=rtype.strip().lower(),
                width=_num(r.get("width_m"), f"{where}.width_m"),
                depth=_num(r.get("depth_m"), f"{where}.depth_m"),
                row=row,
            )
        )
    front = [r for r in rooms if r.row == 0]
    if not front:
        raise BadSketch("at least one room must be in row 0, the entrance side")
    entrance = raw.get("entrance", front[0].name)
    match = next(
        (r for r in rooms if isinstance(entrance, str) and r.name.lower() == entrance.lower()),
        None,
    )
    if match is None:
        raise BadSketch("sketch.entrance must name one of the rooms")
    if match.row != 0:
        raise BadSketch("the entrance room must be in row 0")
    return rooms, match.name


def _slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")
    return s[:24] or "room"


def _layout(rooms: list[SketchRoom]) -> dict[str, tuple[float, float, float, float]]:
    """Room id -> (x0, y0, x1, y1). Rows go back from y=0; rooms go right from x=0."""
    depths = {row: max(r.depth for r in rooms if r.row == row) for row in {r.row for r in rooms}}
    y_of: dict[int, float] = {}
    y = 0.0
    for row in sorted(depths):
        y_of[row] = y
        y += depths[row]
    x_of: dict[int, float] = {}
    boxes: dict[str, tuple[float, float, float, float]] = {}
    for r in rooms:
        x0 = x_of.get(r.row, 0.0)
        y0 = y_of[r.row]
        boxes[_room_id(r)] = (x0, y0, round(x0 + r.width, 3), round(y0 + r.depth, 3))
        x_of[r.row] = round(x0 + r.width, 3)
    return boxes


def _room_id(r: SketchRoom) -> str:
    return f"f0_{_slug(r.name)}"


def _pieces(boxes: dict[str, tuple[float, float, float, float]], filled: Any) -> list[_Piece]:
    polys = {rid: Polygon(_poly(b)) for rid, b in boxes.items()}

    def room_at(x: float, y: float) -> str | None:
        pt = Point(x, y)
        return next((rid for rid, p in polys.items() if p.contains(pt)), None)

    lines: dict[tuple[bool, float], list[tuple[float, float]]] = {}
    for x0, y0, x1, y1 in boxes.values():
        for horizontal, coord, a, b in (
            (True, y0, x0, x1),
            (True, y1, x0, x1),
            (False, x0, y0, y1),
            (False, x1, y0, y1),
        ):
            lines.setdefault((horizontal, round(coord, 3)), []).append((a, b))
    pieces: list[_Piece] = []
    for (horizontal, coord), spans in sorted(lines.items()):
        cuts = sorted({v for span in spans for v in span})
        for a, b in zip(cuts, cuts[1:], strict=False):
            mid = (a + b) / 2
            if not any(s <= a + EPS and b <= e + EPS for s, e in spans):
                continue
            if horizontal:
                minus, plus = (mid, coord - PROBE_M), (mid, coord + PROBE_M)
            else:
                minus, plus = (coord - PROBE_M, mid), (coord + PROBE_M, mid)
            sides = (room_at(*minus), room_at(*plus))
            outside = tuple(
                rid is None and not filled.contains(Point(*pt))
                for rid, pt in zip(sides, (minus, plus), strict=True)
            )
            pieces.append(_Piece(horizontal, coord, a, b, sides, outside))  # type: ignore[arg-type]
    return pieces


def _poly(box: tuple[float, float, float, float]) -> list[list[float]]:
    x0, y0, x1, y1 = box
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


def _walls(pieces: list[_Piece]) -> list[_Wall]:
    """Join touching pieces on one line that have the same thickness into one wall."""
    walls: list[_Wall] = []
    for p in pieces:
        both_rooms = p.sides[0] is not None and p.sides[1] is not None
        thickness = INTERNAL_WALL_M if both_rooms else EXTERNAL_WALL_M
        last = walls[-1] if walls else None
        if (
            last is not None
            and last.horizontal == p.horizontal
            and abs(last.coord - p.coord) < EPS
            and abs(last.b - p.a) < EPS
            and last.thickness == thickness
        ):
            last.b = p.b
            last.pieces.append(p)
        else:
            walls.append(_Wall("", p.horizontal, p.coord, p.a, p.b, thickness, [p]))
    for i, w in enumerate(walls, start=1):
        w.id = f"f0_w{i}"
    return walls


def _wall_json(w: _Wall) -> dict[str, Any]:
    if w.horizontal:
        start, end = [w.a, w.coord], [w.b, w.coord]
    else:
        start, end = [w.coord, w.a], [w.coord, w.b]
    return {"id": w.id, "from": start, "to": end, "thickness": w.thickness}


def _wall_at(walls: list[_Wall], horizontal: bool, coord: float, at: float) -> _Wall | None:
    return next(
        (
            w
            for w in walls
            if w.horizontal == horizontal
            and abs(w.coord - coord) < EPS
            and w.a - EPS <= at <= w.b + EPS
        ),
        None,
    )


def _runs(pieces: list[_Piece], keep: Any) -> list[tuple[bool, float, float, float]]:
    """Contiguous stretches of the kept pieces: (horizontal, coord, a, b)."""
    runs: list[tuple[bool, float, float, float]] = []
    for p in pieces:
        if not keep(p):
            continue
        if runs and runs[-1][0] == p.horizontal and abs(runs[-1][1] - p.coord) < EPS:
            h, c, a, b = runs[-1]
            if abs(b - p.a) < EPS:
                runs[-1] = (h, c, a, p.b)
                continue
        runs.append((p.horizontal, p.coord, p.a, p.b))
    return runs


def _opening(
    oid: str, wall: _Wall, centre: float, width: float, kind: str, sill: float
) -> dict[str, Any]:
    return {
        "id": oid,
        "wall": wall.id,
        "type": kind,
        "offset": round(centre - width / 2 - wall.a, 3),
        "width": width,
        "sill": sill,
        "head": DOOR_HEAD_M,
    }


def draft_plan(raw_sketch: Any) -> dict[str, Any]:
    """The draft plan, its validation and the owner's to-do list. Raises BadSketch."""
    rooms, entrance = parse_sketch(raw_sketch)
    by_id = {_room_id(r): r for r in rooms}
    if len(by_id) != len(rooms):
        raise BadSketch("two room names give the same id; make the names more different")
    boxes = _layout(rooms)
    polys = [Polygon(_poly(b)) for b in boxes.values()]
    union = unary_union(polys)
    parts = list(union.geoms) if hasattr(union, "geoms") else [union]
    filled = unary_union([Polygon(p.exterior) for p in parts])
    pieces = _pieces(boxes, filled)
    walls = _walls(pieces)
    warnings: list[str] = []
    openings: list[dict[str, Any]] = []

    gap = filled.area - union.area
    if gap > 0.05:
        warnings.append(
            f"The rows leave {gap:.1f} m2 inside the house that is in no room (rooms in a row "
            "have different depths). Add a room for it, such as a passage, or change a depth."
        )
    if len(parts) > 1:
        warnings.append("The rooms form separate blocks; check the rows and widths.")

    # Doors: reach every room from the entrance, one door per new room, along shared walls.
    shared: dict[str, list[tuple[str, tuple[bool, float, float, float]]]] = {
        rid: [] for rid in boxes
    }
    for rid in boxes:
        for other in boxes:
            if other == rid:
                continue
            for run in _runs(pieces, lambda p, a=rid, b=other: set(p.sides) == {a, b}):
                shared[rid].append((other, run))
    entrance_id = _room_id(by_id_name(rooms, entrance))
    reached = {entrance_id}
    queue = deque([entrance_id])
    while queue:
        rid = queue.popleft()
        for other, (horizontal, coord, a, b) in shared[rid]:
            if other in reached:
                continue
            width = WET_DOOR_M if _is_wet(by_id[other]) or _is_wet(by_id[rid]) else DOOR_M
            if b - a < width + 2 * CLEAR_M:
                continue
            centre = (a + b) / 2
            wall = _wall_at(walls, horizontal, coord, centre)
            if wall is None:
                continue
            openings.append(_opening(f"f0_d_{other[3:]}", wall, centre, width, "door", 0))
            reached.add(other)
            queue.append(other)
    for rid in boxes:
        if rid not in reached:
            warnings.append(
                f"'{by_id[rid].name}' shares no wall long enough for a door with a room that can "
                "be reached; add a door in the editor."
            )

    # Entrance door on the front wall of the entrance room.
    x0, y0, x1, _ = boxes[entrance_id]
    front_wall = _wall_at(walls, True, y0, (x0 + x1) / 2)
    if front_wall is not None and x1 - x0 >= ENTRANCE_DOOR_M + 2 * CLEAR_M:
        openings.append(
            _opening("f0_d_entrance", front_wall, (x0 + x1) / 2, ENTRANCE_DOOR_M, "door", 0)
        )
    else:
        warnings.append("The entrance room is too narrow for a 1 m entrance door; add one.")

    # One window per room on its longest outside run (not the entrance room's front wall).
    for rid, r in by_id.items():
        if r.type in NO_WINDOW_TYPES:
            continue
        wet = _is_wet(r)
        width, sill = (VENT_M, 1.5) if wet else (WINDOW_M, 0.9)

        def outside_of(p: _Piece, rid: str = rid) -> bool:
            return any(side == rid and p.outside[1 - i] for i, side in enumerate(p.sides))

        runs = [
            run
            for run in _runs(pieces, outside_of)
            if run[3] - run[2] >= width + 2 * CLEAR_M
            and not (rid == entrance_id and run[0] and abs(run[1] - y0) < EPS)
        ]
        if not runs:
            warnings.append(f"'{r.name}' has no outside wall for a window in this sketch.")
            continue
        horizontal, coord, a, b = max(runs, key=lambda run: run[3] - run[2])
        centre = (a + b) / 2
        wall = _wall_at(walls, horizontal, coord, centre)
        if wall is not None:
            openings.append(_opening(f"f0_win_{rid[3:]}", wall, centre, width, "window", sill))

    plan = {
        "units": "m",
        "floors": [
            {
                "level": 0,
                "rooms": [
                    {"id": rid, "type": by_id[rid].type, "polygon": _poly(box)}
                    for rid, box in boxes.items()
                ],
                "walls": [_wall_json(w) for w in walls],
                "openings": openings,
                "columns": [],
            }
        ],
    }
    result = validate_plan(plan)
    return {
        "plan": plan,
        "valid": result.ok,
        "validation": {
            "errors": [{"code": i.code, "message": i.message} for i in result.errors],
            "warnings": [{"code": i.code, "message": i.message} for i in result.warnings],
        },
        "room_names": {rid: by_id[rid].name for rid in boxes},
        "warnings": warnings,
        "notes": [
            "Draft from the owner's measurements: rooms are clear sizes, laid out in the rows "
            "given. Check it against the home and fix it in the plan editor.",
            "Walls: 230 mm on the outside, 115 mm between rooms. Doors and windows are placed "
            "by Naksha, not measured.",
            "One floor only; draw other floors in the editor.",
        ],
    }


def by_id_name(rooms: list[SketchRoom], name: str) -> SketchRoom:
    return next(r for r in rooms if r.name == name)


def _is_wet(r: SketchRoom) -> bool:
    return r.type in WET_TYPES
