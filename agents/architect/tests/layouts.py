"""Sample layouts for tests (hand-written, not model output)."""

from __future__ import annotations

import copy
import random
from typing import Any

TWO_BHK: dict[str, Any] = {
    "floors": [
        {
            "level": 0,
            "rooms": [
                {"id": "living", "type": "living", "x": 0, "y": 0, "w": 4.5, "d": 4},
                {"id": "kitchen", "type": "kitchen", "x": 4.5, "y": 0, "w": 3, "d": 2.5},
                {"id": "toilet", "type": "toilet", "x": 4.5, "y": 2.5, "w": 3, "d": 1.5},
                {"id": "passage", "type": "passage", "x": 0, "y": 4, "w": 7.5, "d": 1.2},
                {"id": "bed1", "type": "bedroom", "x": 0, "y": 5.2, "w": 3.5, "d": 3.5},
                {"id": "bed2", "type": "bedroom", "x": 3.5, "y": 5.2, "w": 4, "d": 3.5},
            ],
            "doors": [
                {"between": ["living", "outside"], "side": "S"},
                {"between": ["living", "kitchen"]},
                {"between": ["living", "passage"]},
                {"between": ["passage", "toilet"]},
                {"between": ["passage", "bed1"]},
                {"between": ["passage", "bed2"]},
            ],
            "windows": [
                {"room": "living", "side": "S"},
                {"room": "living", "side": "W"},
                {"room": "kitchen", "side": "E"},
                {"room": "toilet", "side": "E"},
                {"room": "bed1", "side": "N"},
                {"room": "bed2", "side": "N"},
                {"room": "bed2", "side": "E"},
            ],
        }
    ]
}

G1: dict[str, Any] = {
    "floors": [
        {
            "level": 0,
            "rooms": [
                {"id": "living", "type": "living", "x": 0, "y": 0, "w": 5, "d": 4},
                {"id": "dining", "type": "dining", "x": 5, "y": 0, "w": 3, "d": 4},
                {"id": "kitchen", "type": "kitchen", "x": 5, "y": 4, "w": 3, "d": 3},
                {"id": "stairs", "type": "stairs", "x": 0, "y": 4, "w": 2.5, "d": 3},
                {"id": "puja", "type": "puja", "x": 2.5, "y": 4, "w": 2.5, "d": 1.5},
                {"id": "toilet", "type": "toilet", "x": 2.5, "y": 5.5, "w": 2.5, "d": 1.5},
            ],
            "doors": [
                {"between": ["living", "outside"], "side": "S", "width": 1.2},
                {"between": ["dining", "kitchen"]},
                {"between": ["living", "stairs"]},
                {"between": ["living", "puja"], "width": 0.8},
                {"between": ["stairs", "toilet"]},
            ],
            "windows": [
                {"room": "living", "side": "S"},
                {"room": "dining", "side": "E"},
                {"room": "kitchen", "side": "N"},
            ],
            "open": [["living", "dining"]],
        },
        {
            "level": 1,
            "rooms": [
                {"id": "lounge", "type": "family_lounge", "x": 2.5, "y": 4, "w": 5.5, "d": 3},
                {"id": "stairs", "type": "stairs", "x": 0, "y": 4, "w": 2.5, "d": 3},
                {"id": "master", "type": "bedroom", "x": 0, "y": 0, "w": 4.5, "d": 4},
                {"id": "bed2", "type": "bedroom", "x": 4.5, "y": 0, "w": 3.5, "d": 4},
            ],
            "doors": [
                {"between": ["stairs", "lounge"]},
                {"between": ["lounge", "master"]},
                {"between": ["lounge", "bed2"]},
            ],
            "windows": [
                {"room": "master", "side": "S"},
                {"room": "bed2", "side": "S"},
                {"room": "lounge", "side": "N"},
            ],
        },
    ]
}


def two_bhk() -> dict[str, Any]:
    return copy.deepcopy(TWO_BHK)


def g1() -> dict[str, Any]:
    return copy.deepcopy(G1)


DOOR_NEEDS_M = 1.4  # widest default door (outside, 1.0 m) plus margins


def random_layout(seed: int) -> dict[str, Any] | None:
    """A one-floor layout cut from a rectangle, with doors joining every room.

    Rooms come from random guillotine cuts on a 0.5 m grid; doors follow a spanning tree of
    rooms that share enough wall. Returns None when the rooms cannot all be joined.
    """
    rng = random.Random(seed)  # noqa: S311 - test data, not security
    width, depth = rng.choice(range(12, 31)) / 2, rng.choice(range(12, 31)) / 2
    rects: list[tuple[float, float, float, float]] = []

    def cut(x: float, y: float, w: float, d: float, depth_left: int) -> None:
        can_w, can_d = w >= 5, d >= 5
        if depth_left == 0 or not (can_w or can_d) or (w * d < 20 and rng.random() < 0.5):
            rects.append((x, y, w, d))
            return
        if can_w and (not can_d or w >= d):
            at = rng.choice([v / 2 for v in range(5, int(w * 2) - 4)])
            cut(x, y, at, d, depth_left - 1)
            cut(x + at, y, w - at, d, depth_left - 1)
        else:
            at = rng.choice([v / 2 for v in range(5, int(d * 2) - 4)])
            cut(x, y, w, at, depth_left - 1)
            cut(x, y + at, w, d - at, depth_left - 1)

    cut(0.0, 0.0, width, depth, 4)
    rooms = [
        {"id": f"r{i}", "type": "bedroom", "x": x, "y": y, "w": w, "d": d}
        for i, (x, y, w, d) in enumerate(rects)
    ]

    def shared(a: dict[str, Any], b: dict[str, Any]) -> float:
        ax1, ay1, bx1, by1 = a["x"] + a["w"], a["y"] + a["d"], b["x"] + b["w"], b["y"] + b["d"]
        if ax1 == b["x"] or bx1 == a["x"]:
            return min(ay1, by1) - max(a["y"], b["y"])
        if ay1 == b["y"] or by1 == a["y"]:
            return min(ax1, bx1) - max(a["x"], b["x"])
        return 0.0

    entrance = next((r for r in rooms if r["y"] == 0 and r["w"] >= DOOR_NEEDS_M), None)
    if entrance is None:
        return None
    doors = [{"between": [entrance["id"], "outside"], "side": "S"}]
    joined, frontier = {entrance["id"]}, [entrance]
    while frontier:
        room = frontier.pop()
        for other in rooms:
            if other["id"] not in joined and shared(room, other) >= DOOR_NEEDS_M:
                joined.add(other["id"])
                frontier.append(other)
                doors.append({"between": [room["id"], other["id"]]})
    if len(joined) != len(rooms):
        return None
    return {"floors": [{"level": 0, "rooms": rooms, "doors": doors}]}
