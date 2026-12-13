"""plan_json -> layout (F1.5): round trips, fixtures and plans a layout cannot express."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from agents.architect.decompile import NotEditable, plan_to_layout
from agents.architect.layout import compile_layout
from agents.architect.tests.layouts import g1, random_layout, two_bhk
from agents.common.plan_validator import validate_plan

FIXTURES = Path(__file__).resolve().parents[3] / "fixtures"


def compiled(layout: dict[str, Any]) -> dict[str, Any]:
    return compile_layout(layout).plan


def fixture(name: str) -> dict[str, Any]:
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("make", [two_bhk, g1])
def test_compiled_plans_come_back_unchanged(make):
    plan = compiled(make())
    assert compiled(plan_to_layout(plan)) == plan


def test_round_trip_on_random_layouts():
    seen = 0
    for seed in range(300):
        layout = random_layout(seed)
        if layout is None:
            continue
        plan = compiled(layout)
        assert compiled(plan_to_layout(plan)) == plan, f"seed {seed}"
        seen += 1
    assert seen >= 200  # the generator must really produce layouts


@pytest.mark.parametrize("name", ["plan_2bhk", "plan_g1_villa"])
def test_fixture_plans_become_valid_layouts_with_the_same_rooms(name):
    plan = fixture(name)
    layout = plan_to_layout(plan)
    again = compiled(layout)
    assert validate_plan(again).ok
    for before, after in zip(plan["floors"], again["floors"], strict=True):
        rects = lambda f: sorted(  # noqa: E731
            (r["type"], sorted(map(tuple, r["polygon"]))) for r in f["rooms"]
        )
        assert rects(before) == rects(after)
        kinds = lambda f: sorted(o["type"] for o in f["openings"])  # noqa: E731
        assert kinds(before) == kinds(after), "no door or window is lost"


def test_fixture_room_prefixes_are_stripped():
    layout = plan_to_layout(fixture("plan_g1_villa"))
    ids = [[r["id"] for r in f["rooms"]] for f in layout["floors"]]
    assert "living" in ids[0] and "master_bed" in ids[1]
    assert all(not i.startswith(("g0_", "g1_", "f0_")) for floor in ids for i in floor)


def test_walls_drawn_backwards_measure_offsets_from_their_from_end():
    plan = compiled(two_bhk())
    flipped = copy.deepcopy(plan)
    floor = flipped["floors"][0]
    lengths = {}
    for w in floor["walls"]:
        w["from"], w["to"] = w["to"], w["from"]
        (fx, fy), (tx, ty) = w["from"], w["to"]
        lengths[w["id"]] = abs(fx - tx) + abs(fy - ty)
    for o in floor["openings"]:
        o["offset"] = round(lengths[o["wall"]] - o["offset"] - o["width"], 6)
    assert validate_plan(flipped).ok
    assert plan_to_layout(flipped) == plan_to_layout(plan)


def test_rooms_with_no_wall_between_them_are_open():
    layout = g1()
    plan = compiled(layout)
    want = {
        floor["level"]: sorted(sorted(p) for p in floor.get("open", []))
        for floor in layout["floors"]
    }
    got = {
        f["level"]: sorted(sorted(p) for p in f.get("open", []))
        for f in plan_to_layout(plan)["floors"]
    }
    assert got == want
    assert any(want.values()), "the sample must have an open pair for this test to mean anything"


def test_door_and_window_widths_are_kept():
    plan = compiled(two_bhk())
    widths = sorted(o["width"] for o in plan["floors"][0]["openings"])
    layout = plan_to_layout(plan)["floors"][0]
    assert (
        sorted([d["width"] for d in layout["doors"]] + [w["width"] for w in layout["windows"]])
        == widths
    )


# Plans a layout cannot express: refused with a reason, never half-converted -------------------


def broken(change) -> dict[str, Any]:
    plan = compiled(two_bhk())
    change(plan["floors"][0])
    return plan


def _l_shaped(floor):
    r = floor["rooms"][0]
    (x0, y0), _, (x1, y1), _ = r["polygon"]
    mx, my = (x0 + x1) / 2, (y0 + y1) / 2
    r["polygon"] = [[x0, y0], [x1, y0], [x1, my], [mx, my], [mx, y1], [x0, y1]]


def _diagonal_wall(floor):
    floor["walls"][0]["to"] = [floor["walls"][0]["to"][0] + 1, floor["walls"][0]["to"][1] + 1]


def _odd_type(floor):
    floor["rooms"][0]["type"] = "helipad"


def _bad_id(floor):
    floor["rooms"][0]["id"] = "f0_Living-Room"


def _unknown_wall(floor):
    floor["openings"][0]["wall"] = "f0_wall_999"


def _door_to_nowhere(floor):
    floor["openings"][0]["offset"] = 1000.0


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (_l_shaped, "not an axis-aligned rectangle"),
        (_diagonal_wall, "not horizontal or vertical"),
        (_odd_type, "which layouts do not use"),
        (_bad_id, "cannot be used as a layout room name"),
        (_unknown_wall, "unknown wall"),
        (_door_to_nowhere, "does not sit between rooms"),
    ],
)
def test_inexpressible_plans_are_refused_with_a_reason(change, reason):
    with pytest.raises(NotEditable, match=reason):
        plan_to_layout(broken(change))


def test_a_window_between_two_rooms_is_refused():
    plan = compiled(two_bhk())
    floor = plan["floors"][0]
    inner = next(
        o for o in floor["openings"] if o["type"] == "door" and len(_rooms_at(plan, o)) == 2
    )
    inner["type"] = "window"
    with pytest.raises(NotEditable, match="not on an outside wall of one room"):
        plan_to_layout(plan)


def test_an_upper_floor_door_to_outside_is_refused():
    plan = compiled(g1())
    upper = plan["floors"][1]
    win = next(o for o in upper["openings"] if o["type"] == "window")
    win["type"] = "door"  # a door in an outside wall of floor 1, e.g. onto a balcony we lack
    with pytest.raises(NotEditable, match="leads outside from an upper floor"):
        plan_to_layout(plan)


def _rooms_at(plan: dict[str, Any], opening: dict[str, Any]) -> list[str]:
    from agents.architect.decompile import _sides, _span, _wall_line

    floor = plan["floors"][0]
    walls = {w["id"]: _wall_line(w) for w in floor["walls"]}
    rects = {}
    for r in floor["rooms"]:
        xs = [p[0] for p in r["polygon"]]
        ys = [p[1] for p in r["polygon"]]
        rects[r["id"]] = (min(xs), min(ys), max(xs), max(ys))
    kind, at, _, _ = walls[opening["wall"]]
    a0, a1 = _span(walls[opening["wall"]], opening["offset"], opening["width"])
    return [rid for rid, _ in _sides(rects, kind, at, a0, a1)]


def test_only_the_f_and_g_level_prefixes_are_stripped():
    plan = compiled(two_bhk())
    rooms = plan["floors"][0]["rooms"]
    rooms[0]["id"] = "bed0_x"  # looks like a prefix, but is the room's real name
    rooms[1]["id"] = "g0_kitchen"
    names = [r["id"] for r in plan_to_layout(plan)["floors"][0]["rooms"]]
    assert names[0] == "bed0_x"
    assert names[1] == "kitchen"


def test_a_floor_with_no_rooms_is_refused_with_a_clear_reason():
    plan = compiled(two_bhk())
    plan["floors"][0]["rooms"] = []
    with pytest.raises(NotEditable, match="floor 0 has no rooms"):
        plan_to_layout(plan)
