"""Room layout -> plan_json (S2.1).

The model does not write plan_json directly: walls, opening offsets and reachability are easy
to get subtly wrong, and one retry rarely fixes them. Instead it writes a small *layout*:
rectangular rooms per floor, which rooms have a door between them (or to outside), which
sides get windows, and which neighbouring rooms are open to each other. This module turns a
layout into plan_json with plain code, so the geometry is right by construction, and the plan
validator then checks the result like any other write.

Layout (all lengths in metres, x grows to the east, y to the north)::

    {"floors": [{
        "level": 0,
        "rooms":   [{"id": "living", "type": "living", "x": 0, "y": 0, "w": 4.5, "d": 4}],
        "doors":   [{"between": ["living", "outside"], "side": "S"},
                    {"between": ["living", "kitchen"]}],
        "windows": [{"room": "living", "side": "S"}],
        "open":    [["living", "dining"]]
    }]}

Rules the code applies:
- Every room edge gets a wall: 0.23 m where one side is outside, 0.115 m between two rooms,
  none between rooms listed in ``open``. Collinear wall pieces of the same kind merge.
- Each floor's rooms form one solid block: no overlaps, no holes, no separate blocks, and no
  slivers thinner than ``MIN_GAP_M`` between rooms (unmodelled space is never treated as
  outside).
- A door between two rooms sits in the middle of the edge they share. A door to outside (ground
  floor only), and a window, sits on the named side of the room, on the longest part of that
  side that faces outside. Openings keep ``EDGE_MARGIN_M`` from wall ends and from each other,
  which also clears the corner columns.
- Columns go at every room corner that lies on a wall.
- Room types come from ``ROOM_TYPES``: they feed rule checks later, and free text from the
  model never reaches another agent.
- Plan ids are ``f<level>_<room id>`` for rooms and ``f<level>_wall_<n>`` (``door``, ``win``,
  ``col``) for generated elements, so ids are unique across floors.

Problems are collected, not raised one at a time, and are phrased in the layout's own terms
so the model can fix them all in its one retry.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field
from functools import cache
from typing import Any

from jsonschema import Draft202012Validator
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import unary_union

MAX_FLOORS = 5
MAX_ROOMS_PER_FLOOR = 40
EXTERIOR_WALL_M = 0.23
INTERIOR_WALL_M = 0.115
COLUMN_SIZE_M = (0.23, 0.38)
DOOR_HEAD_M = 2.1
WINDOW_SILL_M = 0.9
HIGH_WINDOW_SILL_M = 1.5  # toilets and baths get a high window
EDGE_MARGIN_M = 0.2  # > half the 0.38 m column: openings clear junctions, columns, each other
MIN_GAP_M = 0.3  # rooms closer than this but not touching leave an unusable sliver
MIN_OPEN_EDGE_M = 0.6  # rooms open to each other must share at least this much edge
GRID_DECIMALS = 2  # coordinates are snapped to 1 cm
STEP_M = 0.05  # search step when the middle of an edge is taken
OUTSIDE = "outside"
ROOM_TYPES = (
    "living",
    "dining",
    "kitchen",
    "bedroom",
    "toilet",
    "bathroom",
    "puja",
    "stairs",
    "passage",
    "foyer",
    "store",
    "utility",
    "wash_area",
    "balcony",
    "family_lounge",
    "study",
    "guest_room",
    "parking",
    "courtyard",
    "pantry",
    "dressing",
    "terrace",
)
WET_TYPES = frozenset({"toilet", "bathroom"})
DOOR_WIDTH_M = {"outside": 1.0, "wet": 0.75, "other": 0.9}
WINDOW_WIDTH_M = {"wet": 0.6, "other": 1.2}
_RESERVED_ID = re.compile(r"^(wall|door|win|col)_[0-9]+$")

_ID = {"type": "string", "pattern": "^[a-z][a-z0-9_]{0,29}$"}
_SIDE = {"enum": ["N", "S", "E", "W"]}
_COORD = {"type": "number", "minimum": 0, "maximum": 100}
_SIZE = {"type": "number", "minimum": 0.9, "maximum": 30}

LAYOUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["floors"],
    "additionalProperties": False,
    "properties": {
        "floors": {
            "type": "array",
            "minItems": 1,
            "maxItems": MAX_FLOORS,
            "items": {
                "type": "object",
                "required": ["level", "rooms", "doors"],
                "additionalProperties": False,
                "properties": {
                    "level": {"type": "integer", "minimum": 0, "maximum": MAX_FLOORS - 1},
                    "rooms": {
                        "type": "array",
                        "minItems": 1,
                        "maxItems": MAX_ROOMS_PER_FLOOR,
                        "items": {
                            "type": "object",
                            "required": ["id", "type", "x", "y", "w", "d"],
                            "additionalProperties": False,
                            "properties": {
                                "id": _ID,
                                "type": {"enum": list(ROOM_TYPES)},
                                "x": _COORD,
                                "y": _COORD,
                                "w": _SIZE,
                                "d": _SIZE,
                            },
                        },
                    },
                    "doors": {
                        "type": "array",
                        "maxItems": 2 * MAX_ROOMS_PER_FLOOR,
                        "items": {
                            "type": "object",
                            "required": ["between"],
                            "additionalProperties": False,
                            "properties": {
                                "between": {
                                    "type": "array",
                                    "items": _ID,
                                    "minItems": 2,
                                    "maxItems": 2,
                                },
                                "side": _SIDE,
                                "width": {"type": "number", "minimum": 0.6, "maximum": 2.0},
                            },
                        },
                    },
                    "windows": {
                        "type": "array",
                        "maxItems": 2 * MAX_ROOMS_PER_FLOOR,
                        "items": {
                            "type": "object",
                            "required": ["room", "side"],
                            "additionalProperties": False,
                            "properties": {
                                "room": _ID,
                                "side": _SIDE,
                                "width": {"type": "number", "minimum": 0.4, "maximum": 3.0},
                            },
                        },
                    },
                    "open": {
                        "type": "array",
                        "maxItems": MAX_ROOMS_PER_FLOOR,
                        "items": {"type": "array", "items": _ID, "minItems": 2, "maxItems": 2},
                    },
                },
            },
        }
    },
}


class LayoutError(Exception):
    """The layout cannot be turned into a plan. ``problems`` are written for the model."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("; ".join(problems))
        self.problems = problems


@dataclass(frozen=True)
class CompiledPlan:
    plan: dict[str, Any]
    labels: dict[str, str]  # plan element id -> how the layout would describe it

    def describe(self, text: str) -> str:
        """``text`` with plan ids replaced by layout terms (for messages to the model)."""
        if not self.labels:
            return text
        ids = sorted(self.labels, key=len, reverse=True)
        pattern = re.compile(r"\b(" + "|".join(map(re.escape, ids)) + r")\b")
        return pattern.sub(lambda m: self.labels[m.group(1)], text)


@dataclass(frozen=True)
class _Room:
    id: str
    type: str
    x0: float
    y0: float
    x1: float
    y1: float

    @property
    def wet(self) -> bool:
        return self.type in WET_TYPES


@dataclass(frozen=True)
class _Edge:
    line: tuple[str, float]  # ("H", y) or ("V", x)
    a0: float
    a1: float
    room: str
    sign: int  # +1: the room lies north/east of the line, -1: south/west


@dataclass
class _Wall:
    id: str
    line: tuple[str, float]
    start: float
    end: float
    exterior: bool


@dataclass
class _Floor:
    level: int
    rooms: dict[str, _Room]
    edges: dict[tuple[str, float], list[_Edge]] = field(default_factory=dict)
    walls: list[_Wall] = field(default_factory=list)
    taken: dict[tuple[str, float], list[tuple[float, float]]] = field(default_factory=dict)


@cache
def _layout_validator() -> Draft202012Validator:
    Draft202012Validator.check_schema(LAYOUT_SCHEMA)
    return Draft202012Validator(LAYOUT_SCHEMA)


def _snap(v: float) -> float:
    return round(float(v), GRID_DECIMALS)


def _overlap(a0: float, a1: float, b0: float, b1: float) -> tuple[float, float] | None:
    lo, hi = max(a0, b0), min(a1, b1)
    return (lo, hi) if hi - lo > 1e-9 else None


def compile_layout(layout: Any) -> CompiledPlan:
    """plan_json for a layout, or LayoutError listing every problem found."""
    schema_errors = sorted(_layout_validator().iter_errors(layout), key=lambda e: list(e.path))
    if schema_errors:
        raise LayoutError(
            [f"{'/'.join(map(str, e.path)) or 'layout'}: {e.message}" for e in schema_errors[:15]]
        )

    problems: list[str] = []
    levels = sorted(f["level"] for f in layout["floors"])
    if levels != list(range(len(levels))):
        problems.append(f"floor levels must be 0, 1, 2... with no gaps or repeats, got {levels}")

    labels: dict[str, str] = {}
    out_floors = []
    for raw in sorted(layout["floors"], key=lambda f: f["level"]):
        floor = _read_rooms(raw, problems)
        _check_room_overlaps(floor, problems)
        if not any(p.startswith(f"floor {floor.level}:") for p in problems):
            _check_solid_block(floor, problems)
        if any(p.startswith(f"floor {floor.level}:") for p in problems):
            continue  # geometry below assumes sane rooms
        _collect_edges(floor)
        open_pairs = _open_pairs(raw, floor, problems)
        _build_walls(floor, open_pairs)
        openings = _place_doors(raw, floor, open_pairs, problems, labels)
        openings += _place_windows(raw, floor, problems, labels)
        out_floors.append(_emit_floor(floor, openings, labels))

    if problems:
        raise LayoutError(problems)
    return CompiledPlan({"units": "m", "floors": out_floors}, labels)


def _read_rooms(raw: dict[str, Any], problems: list[str]) -> _Floor:
    level = raw["level"]
    rooms: dict[str, _Room] = {}
    for r in raw["rooms"]:
        rid = r["id"]
        if rid == OUTSIDE or _RESERVED_ID.match(rid):
            problems.append(f"floor {level}: room id {rid!r} is reserved; choose another")
        elif rid in rooms:
            problems.append(f"floor {level}: room id {rid!r} is used twice")
        x0, y0 = _snap(r["x"]), _snap(r["y"])
        rooms[rid] = _Room(rid, r["type"], x0, y0, _snap(x0 + r["w"]), _snap(y0 + r["d"]))
    return _Floor(level, rooms)


def _check_room_overlaps(floor: _Floor, problems: list[str]) -> None:
    rooms = list(floor.rooms.values())
    for i, a in enumerate(rooms):
        for b in rooms[i + 1 :]:
            if _overlap(a.x0, a.x1, b.x0, b.x1) and _overlap(a.y0, a.y1, b.y0, b.y1):
                problems.append(f"floor {floor.level}: rooms {a.id} and {b.id} overlap")


def _check_solid_block(floor: _Floor, problems: list[str]) -> None:
    """Rooms must form one block with no holes and no thin slivers between rooms."""
    lvl, rooms = floor.level, list(floor.rooms.values())
    for i, a in enumerate(rooms):
        for b in rooms[i + 1 :]:
            gaps = []
            if _overlap(a.y0, a.y1, b.y0, b.y1):
                gaps += [b.x0 - a.x1, a.x0 - b.x1]
            if _overlap(a.x0, a.x1, b.x0, b.x1):
                gaps += [b.y0 - a.y1, a.y0 - b.y1]
            if any(1e-9 < g < MIN_GAP_M for g in gaps):
                problems.append(
                    f"floor {lvl}: rooms {a.id} and {b.id} are less than {MIN_GAP_M} m apart; "
                    "make them touch or move them further apart"
                )
    union = unary_union([box(r.x0, r.y0, r.x1, r.y1) for r in rooms])
    if not isinstance(union, Polygon):
        problems.append(
            f"floor {lvl}: the rooms form {len(union.geoms)} separate blocks; "
            "a floor must be one block (join them with rooms such as a passage)"
        )
    elif union.interiors:
        problems.append(
            f"floor {lvl}: there is a gap enclosed by rooms; fill it with a room "
            "(for example a passage or courtyard)"
        )


def _collect_edges(floor: _Floor) -> None:
    edges: dict[tuple[str, float], list[_Edge]] = defaultdict(list)
    for r in floor.rooms.values():
        edges[("H", r.y0)].append(_Edge(("H", r.y0), r.x0, r.x1, r.id, +1))  # south edge
        edges[("H", r.y1)].append(_Edge(("H", r.y1), r.x0, r.x1, r.id, -1))  # north edge
        edges[("V", r.x0)].append(_Edge(("V", r.x0), r.y0, r.y1, r.id, +1))  # west edge
        edges[("V", r.x1)].append(_Edge(("V", r.x1), r.y0, r.y1, r.id, -1))  # east edge
    floor.edges = dict(edges)


def _side_edge(room: _Room, side: str) -> _Edge:
    if side == "S":
        return _Edge(("H", room.y0), room.x0, room.x1, room.id, +1)
    if side == "N":
        return _Edge(("H", room.y1), room.x0, room.x1, room.id, -1)
    if side == "W":
        return _Edge(("V", room.x0), room.y0, room.y1, room.id, +1)
    return _Edge(("V", room.x1), room.y0, room.y1, room.id, -1)


def _shared(floor: _Floor, a: str, b: str) -> tuple[tuple[str, float], float, float] | None:
    """The edge rooms ``a`` and ``b`` share: (line, start, end), or None."""
    best = None
    for line, edges in floor.edges.items():
        for ea in edges:
            if ea.room != a:
                continue
            for eb in edges:
                if eb.room == b and eb.sign == -ea.sign:
                    span = _overlap(ea.a0, ea.a1, eb.a0, eb.a1)
                    if span and (best is None or span[1] - span[0] > best[2] - best[1]):
                        best = (line, span[0], span[1])
    return best


def _open_pairs(raw: dict[str, Any], floor: _Floor, problems: list[str]) -> set[frozenset[str]]:
    pairs: set[frozenset[str]] = set()
    for a, b in raw.get("open", []):
        where = f"floor {floor.level}: open {a}-{b}"
        if a == b or a not in floor.rooms or b not in floor.rooms:
            problems.append(f"{where}: both rooms must exist on this floor and differ")
            continue
        shared = _shared(floor, a, b)
        if shared is None or shared[2] - shared[1] < MIN_OPEN_EDGE_M:
            problems.append(f"{where}: the rooms must share at least {MIN_OPEN_EDGE_M} m of edge")
            continue
        pairs.add(frozenset((a, b)))
    return pairs


def _build_walls(floor: _Floor, open_pairs: set[frozenset[str]]) -> None:
    """Walls along every room edge, split where the kind changes and merged where it doesn't."""
    n = 0
    for line in sorted(floor.edges):
        edges = floor.edges[line]
        points = sorted({p for e in edges for p in (e.a0, e.a1)})
        pieces: list[tuple[float, float, bool]] = []
        for p, q in zip(points, points[1:], strict=False):
            plus = {e.room for e in edges if e.sign > 0 and e.a0 <= p and q <= e.a1}
            minus = {e.room for e in edges if e.sign < 0 and e.a0 <= p and q <= e.a1}
            if not plus and not minus:
                continue
            if plus and minus and frozenset(plus | minus) in open_pairs:
                continue
            exterior = not (plus and minus)
            if pieces and pieces[-1][1] == p and pieces[-1][2] == exterior:
                pieces[-1] = (pieces[-1][0], q, exterior)
            else:
                pieces.append((p, q, exterior))
        for start, end, exterior in pieces:
            n += 1
            floor.walls.append(_Wall(f"f{floor.level}_wall_{n}", line, start, end, exterior))


def _exterior_spans(floor: _Floor, edge: _Edge) -> list[tuple[float, float]]:
    """Parts of a room edge with no room on the other side."""
    covered = sorted((e.a0, e.a1) for e in floor.edges.get(edge.line, []) if e.sign == -edge.sign)
    spans, cursor = [], edge.a0
    for c0, c1 in covered:
        if c1 <= cursor or c0 >= edge.a1:
            continue
        if c0 > cursor:
            spans.append((cursor, c0))
        cursor = max(cursor, c1)
    if cursor < edge.a1:
        spans.append((cursor, edge.a1))
    return [s for s in spans if s[1] - s[0] > 1e-9]


def _place(
    floor: _Floor, line: tuple[str, float], spans: list[tuple[float, float]], width: float
) -> tuple[float, float] | None:
    """A free span of ``width`` on ``line`` inside one of ``spans``: middle first, then nearby."""
    taken = floor.taken.setdefault(line, [])
    for s0, s1 in sorted(spans, key=lambda s: s[0] - s[1]):  # longest first
        lo, hi = s0 + EDGE_MARGIN_M, s1 - EDGE_MARGIN_M - width
        if hi < lo - 1e-9:
            continue
        mid = round((s0 + s1 - width) / 2, 3)
        steps = int((hi - lo) / STEP_M) + 1
        grid = [round(lo + i * STEP_M, 3) for i in range(steps)] + [round(hi, 3)]
        candidates = [mid] + sorted(grid, key=lambda c: abs(c - mid))
        for start in candidates:
            if not lo - 1e-9 <= start <= hi + 1e-9:
                continue
            end = round(start + width, 3)
            if all(end + EDGE_MARGIN_M <= t0 or start >= t1 + EDGE_MARGIN_M for t0, t1 in taken):
                taken.append((start, end))
                return start, end
    return None


def _wall_at(floor: _Floor, line: tuple[str, float], start: float, end: float) -> _Wall | None:
    for w in floor.walls:
        if w.line == line and w.start - 1e-9 <= start and end <= w.end + 1e-9:
            return w
    return None


def _opening(
    floor: _Floor,
    oid: str,
    kind: str,
    line: tuple[str, float],
    span: tuple[float, float],
    sill: float,
    head: float,
) -> dict[str, Any] | None:
    wall = _wall_at(floor, line, *span)
    if wall is None:
        return None
    return {
        "id": oid,
        "wall": wall.id,
        "type": kind,
        "offset": round(span[0] - wall.start, 3),
        "width": round(span[1] - span[0], 3),
        "sill": sill,
        "head": head,
    }


def _place_doors(
    raw: dict[str, Any],
    floor: _Floor,
    open_pairs: set[frozenset[str]],
    problems: list[str],
    labels: dict[str, str],
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    seen: set[frozenset[str]] = set()
    for n, door in enumerate(raw["doors"], start=1):
        a, b = door["between"]
        where = f"floor {floor.level}: door {a}-{b}"
        rooms = [r for r in (a, b) if r != OUTSIDE]
        if a == b or any(r not in floor.rooms for r in rooms) or not rooms:
            problems.append(
                f"{where}: name two different rooms on this floor, or a room and outside"
            )
            continue
        pair = frozenset((a, b))
        if pair in seen:
            problems.append(f"{where}: listed twice")
            continue
        seen.add(pair)
        oid = f"f{floor.level}_door_{n}"
        if OUTSIDE in pair:
            room = floor.rooms[rooms[0]]
            side = door.get("side")
            if floor.level > 0:
                problems.append(f"{where}: doors to outside are only possible on floor 0")
                continue
            if side is None:
                problems.append(f"{where}: a door to outside needs a side (N, S, E or W)")
                continue
            edge = _side_edge(room, side)
            spans = _exterior_spans(floor, edge)
            width = door.get("width", DOOR_WIDTH_M["outside"])
            what = f"the {side} side of {room.id} has no outside wall long enough"
            labels[oid] = f"door from {room.id} to outside"
        else:
            if pair in open_pairs:
                problems.append(
                    f"{where}: these rooms are listed as open to each other; drop the door"
                )
                continue
            shared = _shared(floor, a, b)
            if shared is None:
                problems.append(f"{where}: the rooms do not touch")
                continue
            edge = _Edge(shared[0], shared[1], shared[2], a, 0)
            spans = [(shared[1], shared[2])]
            wet = floor.rooms[a].wet or floor.rooms[b].wet
            width = door.get("width", DOOR_WIDTH_M["wet" if wet else "other"])
            what = "their shared wall is too short for the door"
            labels[oid] = f"door between {a} and {b}"
        span = _place(floor, edge.line, spans, width)
        opening = span and _opening(floor, oid, "door", edge.line, span, 0, DOOR_HEAD_M)
        if not opening:
            problems.append(f"{where}: {what} (needs {width + 2 * EDGE_MARGIN_M:.2f} m free)")
            labels.pop(oid, None)
            continue
        out.append(opening)
    return out


def _place_windows(
    raw: dict[str, Any], floor: _Floor, problems: list[str], labels: dict[str, str]
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for n, win in enumerate(raw.get("windows", []), start=1):
        rid, side = win["room"], win["side"]
        where = f"floor {floor.level}: window in {rid} ({side})"
        room = floor.rooms.get(rid)
        if room is None:
            problems.append(f"{where}: no such room on this floor")
            continue
        edge = _side_edge(room, side)
        width = win.get("width", WINDOW_WIDTH_M["wet" if room.wet else "other"])
        span = _place(floor, edge.line, _exterior_spans(floor, edge), width)
        sill = HIGH_WINDOW_SILL_M if room.wet else WINDOW_SILL_M
        oid = f"f{floor.level}_win_{n}"
        opening = span and _opening(floor, oid, "window", edge.line, span, sill, DOOR_HEAD_M)
        if not opening:
            problems.append(f"{where}: that side has no free outside wall of {width:.2f} m")
            continue
        labels[oid] = f"window in {rid} ({side} side)"
        out.append(opening)
    return out


def _emit_floor(
    floor: _Floor, openings: list[dict[str, Any]], labels: dict[str, str]
) -> dict[str, Any]:
    lvl = floor.level
    rooms = []
    for r in floor.rooms.values():
        pid = f"f{lvl}_{r.id}"
        labels[pid] = f"{r.id} (floor {lvl})"
        rooms.append(
            {
                "id": pid,
                "type": r.type,
                "polygon": [[r.x0, r.y0], [r.x1, r.y0], [r.x1, r.y1], [r.x0, r.y1]],
            }
        )
    walls = []
    for w in floor.walls:
        kind, at = w.line
        a, b = ([w.start, at], [w.end, at]) if kind == "H" else ([at, w.start], [at, w.end])
        axis = f"y={at}" if kind == "H" else f"x={at}"
        labels[w.id] = f"wall on {axis} from {w.start} to {w.end} (floor {lvl})"
        thickness = EXTERIOR_WALL_M if w.exterior else INTERIOR_WALL_M
        walls.append({"id": w.id, "from": a, "to": b, "thickness": thickness})
    rects = floor.rooms.values()
    lines = [LineString([(w["from"][0], w["from"][1]), (w["to"][0], w["to"][1])]) for w in walls]
    corners = sorted(
        (x, y)
        for x, y in {(x, y) for r in rects for x in (r.x0, r.x1) for y in (r.y0, r.y1)}
        if any(line.distance(Point(x, y)) < 1e-9 for line in lines)
    )
    columns = [
        {"id": f"f{lvl}_col_{i}", "at": [x, y], "size": list(COLUMN_SIZE_M)}
        for i, (x, y) in enumerate(corners, start=1)
    ]
    return {"level": lvl, "rooms": rooms, "walls": walls, "openings": openings, "columns": columns}
