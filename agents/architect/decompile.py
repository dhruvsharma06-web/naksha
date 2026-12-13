"""plan_json -> room layout (F1.5 edits): the inverse of agents/architect/layout.py.

An edit gives the Architect's model the current design in the form it writes (a layout), so it
can change only what the owner asked for. The plan must be one the layout can express:

- every floor has rooms, and every room is an axis-aligned rectangle; its id is
  ``f<level>_<name>`` or ``g<level>_<name>`` (the fixtures), else the whole id is the name;
  the edited plan uses the compiler's ``f<level>_`` ids;
- every door joins two rooms on either side of its wall, or one room and outside (ground floor);
- every window sits on a wall with a room on one side only;
- neighbouring rooms with no wall along their shared edge are "open" to each other.

Rooms, door and window widths, which rooms a door joins and which rooms are open to each other
are kept. An edited version is *rebuilt* by the compiler, so these follow its rules rather than
the base plan: exact door and window positions, sill and head heights, wall thickness, wall and
opening ids, and columns (a plan the compiler made comes back unchanged; CR-21 tells the web
app). Anything a layout cannot express raises ``NotEditable`` with a reason, rather than
silently dropping part of the design.
"""

from __future__ import annotations

import re
from typing import Any

from shapely.geometry import LineString, MultiLineString
from shapely.ops import unary_union

from agents.architect.layout import MIN_OPEN_EDGE_M, OUTSIDE, ROOM_TYPES

_LAYOUT_ID = re.compile(r"^[a-z][a-z0-9_]{0,29}$")
_EPS = 1e-6


class NotEditable(Exception):
    """The plan cannot be expressed as a layout; the message says why (our own wording)."""


def _rect(room: dict[str, Any]) -> tuple[float, float, float, float]:
    pts = [tuple(map(float, p)) for p in room["polygon"]]
    if len(pts) == 5 and pts[0] == pts[-1]:
        pts = pts[:4]
    xs, ys = sorted({x for x, _ in pts}), sorted({y for _, y in pts})
    corners = {(x, y) for x in xs for y in ys}
    if len(pts) != 4 or len(xs) != 2 or len(ys) != 2 or set(pts) != corners:
        raise NotEditable(f"room {room['id']} is not an axis-aligned rectangle")
    return xs[0], ys[0], xs[1], ys[1]


def _sides(
    rects: dict[str, tuple[float, float, float, float]], kind: str, at: float, a0: float, a1: float
) -> list[tuple[str, str]]:
    """Rooms with an edge on line (kind, at) covering [a0, a1], each with the side it is on."""
    out = []
    for rid, (x0, y0, x1, y1) in rects.items():
        lo, hi = (x0, x1) if kind == "H" else (y0, y1)
        if lo - _EPS > a0 or a1 > hi + _EPS:
            continue
        near, far = (y0, y1) if kind == "H" else (x0, x1)
        if abs(near - at) < _EPS:
            out.append((rid, "S" if kind == "H" else "W"))
        elif abs(far - at) < _EPS:
            out.append((rid, "N" if kind == "H" else "E"))
    return out


def _wall_line(wall: dict[str, Any]) -> tuple[str, float, float, float]:
    """(kind, at, from, to) of a wall along its own direction: from > to when it runs backwards."""
    (fx, fy), (tx, ty) = wall["from"], wall["to"]
    if abs(fy - ty) < _EPS:
        return "H", float(fy), float(fx), float(tx)
    if abs(fx - tx) < _EPS:
        return "V", float(fx), float(fy), float(ty)
    raise NotEditable(f"wall {wall['id']} is not horizontal or vertical")


def _span(
    wall: tuple[str, float, float, float], offset: float, width: float
) -> tuple[float, float]:
    """The opening's span on the wall's line; offsets run from the wall's ``from`` end."""
    _, _, start, end = wall
    if end >= start:
        return start + offset, start + offset + width
    return start - offset - width, start - offset


def _floor_layout(floor: dict[str, Any]) -> dict[str, Any]:
    lvl = floor["level"]
    if not floor["rooms"]:
        raise NotEditable(f"floor {lvl} has no rooms")
    prefix = re.compile(rf"^[fg]{lvl}_(.+)$")
    rects: dict[str, tuple[float, float, float, float]] = {}
    rooms = []
    for r in floor["rooms"]:
        m = prefix.match(r["id"])
        rid = m.group(1) if m else r["id"]
        if not _LAYOUT_ID.match(rid) or rid == OUTSIDE or rid in rects:
            raise NotEditable(f"room id {r['id']} cannot be used as a layout room name")
        if r["type"] not in ROOM_TYPES:
            raise NotEditable(f"room {r['id']} has type {r['type']!r}, which layouts do not use")
        x0, y0, x1, y1 = _rect(r)
        rects[rid] = (x0, y0, x1, y1)
        rooms.append(
            {
                "id": rid,
                "type": r["type"],
                "x": round(x0, 3),
                "y": round(y0, 3),
                "w": round(x1 - x0, 3),
                "d": round(y1 - y0, 3),
            }
        )

    walls = {w["id"]: _wall_line(w) for w in floor["walls"]}
    doors, windows = [], []
    for o in floor["openings"]:
        if o["wall"] not in walls:
            raise NotEditable(f"opening {o['id']} is on an unknown wall")
        kind, at, _, _ = walls[o["wall"]]
        a0, a1 = _span(walls[o["wall"]], float(o["offset"]), float(o["width"]))
        sides = _sides(rects, kind, at, a0, a1)
        if o["type"] == "door":
            if len(sides) == 2:
                doors.append({"between": [sides[0][0], sides[1][0]], "width": o["width"]})
            elif len(sides) == 1 and lvl == 0:
                rid, side = sides[0]
                doors.append({"between": [rid, OUTSIDE], "side": side, "width": o["width"]})
            elif len(sides) == 1:
                raise NotEditable(f"door {o['id']} leads outside from an upper floor")
            else:
                raise NotEditable(f"door {o['id']} does not sit between rooms")
        else:
            if len(sides) != 1:
                raise NotEditable(f"window {o['id']} is not on an outside wall of one room")
            rid, side = sides[0]
            windows.append({"room": rid, "side": side, "width": o["width"]})

    open_pairs = _open_pairs(rects, list(walls.values()))
    out: dict[str, Any] = {"level": lvl, "rooms": rooms, "doors": doors, "windows": windows}
    if open_pairs:
        out["open"] = open_pairs
    return out


def _open_pairs(
    rects: dict[str, tuple[float, float, float, float]],
    walls: list[tuple[str, float, float, float]],
) -> list[list[str]]:
    """Neighbouring rooms whose whole shared edge (at least MIN_OPEN_EDGE_M) has no wall."""
    lines = [
        LineString([(a0, at), (a1, at)]) if kind == "H" else LineString([(at, a0), (at, a1)])
        for kind, at, a0, a1 in walls
        if abs(a1 - a0) > _EPS
    ]
    walled = unary_union(lines) if lines else MultiLineString()
    ids = sorted(rects)
    pairs = []
    for i, a in enumerate(ids):
        ax0, ay0, ax1, ay1 = rects[a]
        for b in ids[i + 1 :]:
            bx0, by0, bx1, by1 = rects[b]
            shared = None
            if abs(ax1 - bx0) < _EPS or abs(bx1 - ax0) < _EPS:
                x = ax1 if abs(ax1 - bx0) < _EPS else ax0
                lo, hi = max(ay0, by0), min(ay1, by1)
                shared = LineString([(x, lo), (x, hi)]) if hi - lo > _EPS else None
            elif abs(ay1 - by0) < _EPS or abs(by1 - ay0) < _EPS:
                y = ay1 if abs(ay1 - by0) < _EPS else ay0
                lo, hi = max(ax0, bx0), min(ax1, bx1)
                shared = LineString([(lo, y), (hi, y)]) if hi - lo > _EPS else None
            if shared is None or shared.length < MIN_OPEN_EDGE_M - _EPS:
                continue
            if shared.intersection(walled).length < _EPS:
                pairs.append([a, b])
    return pairs


def plan_to_layout(plan: dict[str, Any]) -> dict[str, Any]:
    """The layout for a plan, or NotEditable. The plan should already have passed validation."""
    floors = sorted(plan["floors"], key=lambda f: f["level"])
    return {"floors": [_floor_layout(f) for f in floors]}
