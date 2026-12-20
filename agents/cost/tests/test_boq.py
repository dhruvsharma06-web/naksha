"""BOQ takeoff tests. Expected numbers are worked out by hand and written as sums so each one can
be checked. Wall clear height = 3.0 storey - 0.15 slab = 2.85 m.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
from shapely.geometry import Polygon

from agents.cost import boq

FIXTURES = Path(__file__).resolve().parents[3] / "fixtures"
H = 2.85


def load(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def lines_by_item(lines: list[dict]) -> dict[str, dict]:
    return {line["item"]: line for line in lines}


def wall(wid, a, b, t=0.23):
    return {"id": wid, "from": list(a), "to": list(b), "thickness": t}


def box_plan(columns=False) -> dict:
    """One 4 x 3 m room, four 230 mm walls, a door in the south wall, a window in the north."""
    return {
        "units": "m",
        "floors": [
            {
                "level": 0,
                "rooms": [
                    {"id": "r", "type": "living", "polygon": [[0, 0], [4, 0], [4, 3], [0, 3]]}
                ],
                "walls": [
                    wall("ws", (0, 0), (4, 0)),
                    wall("we", (4, 0), (4, 3)),
                    wall("wn", (4, 3), (0, 3)),
                    wall("ww", (0, 3), (0, 0)),
                ],
                "openings": [
                    {
                        "id": "d",
                        "wall": "ws",
                        "type": "door",
                        "offset": 1,
                        "width": 1,
                        "sill": 0,
                        "head": 2.1,
                    },
                    {
                        "id": "win",
                        "wall": "wn",
                        "type": "window",
                        "offset": 1.5,
                        "width": 1.2,
                        "sill": 0.9,
                        "head": 2.1,
                    },
                ],
                "columns": [
                    {"id": f"c{i}", "at": list(p), "size": [0.23, 0.23]}
                    for i, p in enumerate([(0, 0), (4, 0), (4, 3), (0, 3)])
                ]
                if columns
                else [],
            }
        ],
    }


def two_room_plan() -> dict:
    """6 x 3 m box split by a 115 mm wall at x = 3 (T junctions at both ends), with a door in it."""
    return {
        "units": "m",
        "floors": [
            {
                "level": 0,
                "rooms": [
                    {"id": "bed", "type": "bedroom", "polygon": [[0, 0], [3, 0], [3, 3], [0, 3]]},
                    {"id": "wc", "type": "Toilet", "polygon": [[3, 0], [6, 0], [6, 3], [3, 3]]},
                ],
                "walls": [
                    wall("ws", (0, 0), (6, 0)),
                    wall("we", (6, 0), (6, 3)),
                    wall("wn", (6, 3), (0, 3)),
                    wall("ww", (0, 3), (0, 0)),
                    wall("wi", (3, 0), (3, 3), 0.115),
                ],
                "openings": [
                    {
                        "id": "entry",
                        "wall": "ww",
                        "type": "door",
                        "offset": 1,
                        "width": 1,
                        "sill": 0,
                        "head": 2.1,
                    },
                    {
                        "id": "d",
                        "wall": "wi",
                        "type": "door",
                        "offset": 1,
                        "width": 0.8,
                        "sill": 0,
                        "head": 2.1,
                    },
                ],
                "columns": [],
            }
        ],
    }


# ---------------------------------------------------------------------------
# one room, by hand


def test_box_measurements():
    (f,) = boq.measure(box_plan())
    # footprint: 4.23 x 3.23 outside - 3.77 x 2.77 inside = centre-line 14 m x 0.23
    assert f.masonry_area_by_thickness[0.23] == pytest.approx(4.23 * 3.23 - 3.77 * 2.77)
    assert f.masonry_area_by_thickness[0.23] == pytest.approx(14 * 0.23)
    assert f.external_face_length == pytest.approx(2 * (4.23 + 3.23))
    assert f.internal_face_length == pytest.approx(2 * (3.77 + 2.77))
    # door 1 x 2.1, window 1.2 x 1.2; both in outer walls: one face each side
    assert f.external_opening_area == pytest.approx(2.1 + 1.44)
    assert f.internal_opening_area == pytest.approx(2.1 + 1.44)
    assert f.opening_volume_by_thickness[0.23] == pytest.approx((2.1 + 1.44) * 0.23)
    # lintels: door 0.85..2.15 = 1.3 m, window 1.35..2.85 = 1.5 m, 0.15 deep
    assert f.lintel_volume_by_thickness[0.23] == pytest.approx((1.3 + 1.5) * 0.15 * 0.23)
    assert f.floor_area_dry == pytest.approx(3.77 * 2.77)
    assert f.floor_area_wet == 0
    assert f.slab_area == pytest.approx(4.23 * 3.23)


def test_box_lines():
    got = lines_by_item(boq.takeoff(box_plan()))
    masonry = 14 * 0.23 * H - (2.1 + 1.44) * 0.23 - (1.3 + 1.5) * 0.15 * 0.23
    expected = {
        "RCC slab": ("m3", round(4.23 * 3.23 * 0.15, 2), "structure"),
        "RCC lintels": ("m3", round((1.3 + 1.5) * 0.15 * 0.23, 2), "structure"),
        "Brick masonry, 230 mm walls": ("m3", round(masonry, 2), "masonry"),
        "Door, 1000 x 2100 mm": ("nos", 1, "doors_windows"),
        "Window, 1200 x 1200 mm": ("nos", 1, "doors_windows"),
        "External plaster on walls": ("m2", round(14.92 * H - 3.54, 2), "plastering"),
        "Internal plaster on walls": ("m2", round(13.08 * H - 3.54, 2), "plastering"),
        "Ceiling plaster": ("m2", round(3.77 * 2.77, 2), "plastering"),
        "Flooring, other rooms": ("m2", round(3.77 * 2.77, 2), "flooring"),
        "Exterior paint": ("m2", round(14.92 * H - 3.54, 2), "painting"),
        "Interior paint, walls": ("m2", round(13.08 * H - 3.54, 2), "painting"),
        "Interior paint, ceilings": ("m2", round(3.77 * 2.77, 2), "painting"),
    }
    assert set(got) == set(expected)  # no columns, no wet rooms: those lines are left out
    for item, (unit, qty, stage) in expected.items():
        assert got[item] == {"item": item, "unit": unit, "quantity": qty, "stage": stage}
    assert got["Brick masonry, 230 mm walls"]["quantity"] == 8.27


def test_columns_are_cut_out_of_masonry():
    (plain,) = boq.measure(box_plan())
    (with_cols,) = boq.measure(box_plan(columns=True))
    # 230 x 230 columns sit inside the filled corners
    assert with_cols.masonry_area_by_thickness[0.23] == pytest.approx(
        plain.masonry_area_by_thickness[0.23] - 4 * 0.23 * 0.23
    )
    assert with_cols.column_volume == pytest.approx(4 * 0.23 * 0.23 * H)
    assert with_cols.external_face_length == pytest.approx(plain.external_face_length)
    assert lines_by_item(boq.takeoff(box_plan(columns=True)))["RCC columns"]["quantity"] == 0.6


# ---------------------------------------------------------------------------
# two thicknesses, T junctions, wet room, inner door


def test_two_rooms_split_by_thickness():
    (f,) = boq.measure(two_room_plan())
    assert f.masonry_area_by_thickness[0.23] == pytest.approx(18 * 0.23)
    # inner wall runs between the outer walls' inner faces: 3 - 0.23 = 2.77 m
    assert f.masonry_area_by_thickness[0.115] == pytest.approx(2.77 * 0.115)
    clear = (3 - 0.115 - 0.0575) * 2.77
    assert f.floor_area_dry == pytest.approx(clear)
    assert f.floor_area_wet == pytest.approx(clear)  # "Toilet": case does not matter
    assert f.external_face_length == pytest.approx(2 * (6.23 + 3.23))
    assert f.internal_face_length == pytest.approx(2 * 2 * (2.8275 + 2.77))
    # entry 1 x 2.1 in an outer wall; inner door 0.8 x 2.1 on both faces
    assert f.external_opening_area == pytest.approx(2.1)
    assert f.internal_opening_area == pytest.approx(2.1 + 2 * 1.68)


def test_two_rooms_lines():
    got = lines_by_item(boq.takeoff(two_room_plan()))
    inner = 2.77 * 0.115 * H - 1.68 * 0.115 - 1.1 * 0.15 * 0.115
    outer = 18 * 0.23 * H - 2.1 * 0.23 - 1.3 * 0.15 * 0.23
    assert got["Brick masonry, 115 mm walls"]["quantity"] == round(inner, 2) == 0.70
    assert got["Brick masonry, 230 mm walls"]["quantity"] == round(outer, 2)
    assert got["Internal plaster on walls"]["quantity"] == round(22.39 * H - (2.1 + 3.36), 2)
    assert got["Flooring, toilets and wet areas"]["quantity"] == round(2.8275 * 2.77, 2)
    assert got["Door, 800 x 2100 mm"]["quantity"] == 1


# ---------------------------------------------------------------------------
# fixtures/plan_2bhk.json, by hand (columns 230 x 380 at wall junctions)


def test_2bhk_masonry_columns_and_lintels():
    (f,) = boq.measure(load("plan_2bhk.json"))
    # outer walls: centre-line 40 m x 0.23 = 9.2; columns cut 4 x 0.07015 (corners)
    # + 3 x 0.0529 (S/N mid) + 2 x 0.0874 (W/E at y = 6.2)
    assert f.masonry_area_by_thickness[0.23] == pytest.approx(
        9.2 - (4 * 0.07015 + 3 * 0.0529 + 2 * 0.0874)
    )
    # inner walls: clear lengths 8.77 + 8.77 + 4.8275 + 4.6275 + 4.6275 + 1.485 = 33.1075 m;
    # columns cut 3 x 0.008625 (c2, c8, c9) + 0.0416875 (c4)
    assert f.masonry_area_by_thickness[0.115] == pytest.approx(
        33.1075 * 0.115 - (3 * 0.008625 + 0.0416875)
    )
    assert f.opening_volume_by_thickness[0.23] == pytest.approx((2.1 + 1.44 + 3 * 1.8) * 0.23)
    assert f.opening_volume_by_thickness[0.115] == pytest.approx((4 * 1.89 + 1.575 + 1.68) * 0.115)
    assert f.lintel_volume_by_thickness[0.23] == pytest.approx((1.3 + 1.5 + 3 * 1.8) * 0.15 * 0.23)
    assert f.lintel_volume_by_thickness[0.115] == pytest.approx(
        (4 * 1.2 + 1.05 + 1.1) * 0.15 * 0.115
    )
    assert f.column_volume == pytest.approx(10 * 0.23 * 0.38 * H)


def test_2bhk_faces_floors_and_slab():
    (f,) = boq.measure(load("plan_2bhk.json"))
    # outer face 2 x (9.23 + 11.23), plus 0.15 for each of 7 columns that stick out 75 mm
    assert f.external_face_length == pytest.approx(40.92 + 7 * 0.15)
    # room clear perimeters, plus the notch column c4 makes in the passage (2 x 0.1325)
    perimeters = 19.31 + 17.31 + 19.71 + 16.91 + 8.34 + 6.625 + 15.71
    assert f.internal_face_length == pytest.approx(perimeters + 0.265)
    dry = 23.292825 + 18.465325 + 9.484975 + 17.70744375 + 2.7052125 + 14.93094375
    assert f.floor_area_dry == pytest.approx(dry)
    assert f.floor_area_wet == pytest.approx(1.485 * 2.685)
    assert f.slab_area == pytest.approx(9.23 * 11.23 + 7 * 0.23 * 0.075)


def test_2bhk_lines():
    got = lines_by_item(boq.takeoff(load("plan_2bhk.json")))
    qty = {item: line["quantity"] for item, line in got.items()}
    assert qty["Door, 900 x 2100 mm"] == 4
    assert qty["Door, 1000 x 2100 mm"] == 1
    assert qty["Door, 750 x 2100 mm"] == 1
    assert qty["Door, 800 x 2100 mm"] == 1
    assert qty["Window, 1500 x 1200 mm"] == 3
    assert qty["Window, 1200 x 1200 mm"] == 1
    assert qty["RCC columns"] == 2.49
    assert qty["Brick masonry, 230 mm walls"] == 22.13
    assert qty["Brick masonry, 115 mm walls"] == 9.29
    assert qty["RCC lintels"] == 0.40
    assert qty["RCC slab"] == 15.57
    assert qty["External plaster on walls"] == 110.67
    assert qty["Internal plaster on walls"] == 266.34
    assert qty["Flooring, other rooms"] == 86.59
    assert qty["Flooring, toilets and wet areas"] == 3.99
    assert qty["Ceiling plaster"] == 90.57


# ---------------------------------------------------------------------------
# properties and contract shape


def test_lines_match_contract_shape_and_stage_order():
    for name in ("plan_2bhk.json", "plan_g1_villa.json"):
        lines = boq.takeoff(load(name))
        assert lines
        for line in lines:
            assert set(line) == {"item", "unit", "quantity", "stage"}
            assert isinstance(line["item"], str) and line["item"]
            assert line["unit"] in {"m2", "m3", "nos"}
            assert line["quantity"] > 0
            assert line["stage"] in boq.STAGES
        order = [boq.STAGES.index(line["stage"]) for line in lines]
        assert order == sorted(order)
    doors = [
        line["item"]
        for line in boq.takeoff(load("plan_2bhk.json"))
        if line["item"].startswith("Door")
    ]
    assert doors == [
        "Door, 750 x 2100 mm",
        "Door, 800 x 2100 mm",
        "Door, 900 x 2100 mm",
        "Door, 1000 x 2100 mm",
    ]


def test_more_walls_more_masonry():
    base = boq.measure(box_plan())[0].masonry_area_by_thickness
    plan = box_plan()
    plan["floors"][0]["walls"].append(wall("wi", (2, 0), (2, 3), 0.115))
    more = boq.measure(plan)[0].masonry_area_by_thickness
    assert more[0.23] == pytest.approx(base[0.23])
    assert more[0.115] == pytest.approx(2.77 * 0.115)


def test_openings_reduce_masonry_and_plaster():
    with_openings = lines_by_item(boq.takeoff(box_plan()))
    plan = box_plan()
    plan["floors"][0]["openings"].pop()  # drop the window; the door must stay (entrance)
    without = lines_by_item(boq.takeoff(plan))
    for item in (
        "Brick masonry, 230 mm walls",
        "External plaster on walls",
        "Internal plaster on walls",
    ):
        assert with_openings[item]["quantity"] < without[item]["quantity"]
    assert without["RCC lintels"]["quantity"] < with_openings["RCC lintels"]["quantity"]
    assert "Window, 1200 x 1200 mm" not in without


def test_villa_stair_hole_and_no_flooring_on_stairs():
    villa = load("plan_g1_villa.json")
    ground, first = boq.measure(villa)
    assert (ground.level, first.level) == (0, 1)
    stairs0 = next(r for r in villa["floors"][0]["rooms"] if r["type"] == "stairs")
    # the same ground floor as a single-storey house: its slab is a roof with no stair hole
    single = {"units": "m", "floors": [villa["floors"][0]]}
    (roof,) = boq.measure(single)
    # stair rooms get no flooring: call the stair room a lobby and the dry floor area grows by
    # the stair room's clear area
    as_lobby = copy.deepcopy(single)
    next(r for r in as_lobby["floors"][0]["rooms"] if r["type"] == "stairs")["type"] = "lobby"
    (lobby,) = boq.measure(as_lobby)
    stair_clear = lobby.floor_area_dry - roof.floor_area_dry
    assert stair_clear > 0
    assert lobby.floor_area_wet == pytest.approx(roof.floor_area_wet)
    # the hole is that clear area: the slab still bears on the walls around the stairwell
    assert roof.slab_area - ground.slab_area == pytest.approx(stair_clear)
    assert stair_clear < Polygon(stairs0["polygon"]).area


def test_stairs_cut_the_slab_only_below_another_floor():
    plan = box_plan()
    plan["floors"][0]["rooms"][0]["type"] = "stairs"
    (only,) = boq.measure(plan)
    assert only.slab_area == pytest.approx(4.23 * 3.23)  # roof: no opening
    upper = copy.deepcopy(plan["floors"][0])
    upper["level"] = 1
    for group in ("rooms", "walls", "openings", "columns"):
        for el in upper[group]:
            el["id"] = "u" + el["id"]
            if group == "openings":
                el["wall"] = "u" + el["wall"]
    upper["openings"] = [o for o in upper["openings"] if o["type"] == "window"]
    plan["floors"].append(upper)
    ground, top = boq.measure(plan)
    # the stair room's clear area (inside the wall faces), not its centre-line area
    assert ground.slab_area == pytest.approx(4.23 * 3.23 - 3.77 * 2.77)
    assert top.slab_area == pytest.approx(4.23 * 3.23)


def test_invalid_plan_is_rejected_with_issues():
    plan = box_plan()
    plan["floors"][0]["openings"][0]["wall"] = "missing"
    with pytest.raises(boq.InvalidPlan) as err:
        boq.takeoff(plan)
    assert err.value.issues
    assert "plan is not valid" in str(err.value)
    with pytest.raises(boq.InvalidPlan):
        boq.takeoff({"units": "ft", "floors": []})


def test_assumptions_table_has_a_note_for_every_value():
    table = boq.assumptions()
    assert {row["name"] for row in table} == set(boq.ASSUMPTIONS)
    assert all(row["note"] and row["unit"] for row in table)
    assert boq.NOT_MEASURED
    assert boq.wall_height() == pytest.approx(H)


# ---------------------------------------------------------------------------
# edge cases found in review


def bare_floor(rooms=(), columns=()) -> dict:
    return {
        "units": "m",
        "floors": [
            {
                "level": 0,
                "rooms": list(rooms),
                "walls": [],
                "openings": [],
                "columns": list(columns),
            }
        ],
    }


ROOM = {"id": "r", "type": "living", "polygon": [[0, 0], [4, 0], [4, 3], [0, 3]]}


def test_floor_with_nothing_gives_no_lines():
    assert boq.takeoff(bare_floor()) == []


def test_rooms_only_floor_has_floor_and_slab_but_no_walls():
    got = lines_by_item(boq.takeoff(bare_floor([ROOM])))
    assert got["Flooring, other rooms"]["quantity"] == 12
    assert got["RCC slab"]["quantity"] == round(12 * 0.15, 2)
    assert not any(item.startswith(("Brick", "External", "Internal")) for item in got)


def test_columns_only_floor():
    col = {"id": "c", "at": [0, 0], "size": [0.23, 0.23]}
    got = lines_by_item(boq.takeoff(bare_floor([ROOM], [col])))
    assert got["RCC columns"]["quantity"] == round(0.23 * 0.23 * H, 2)
    assert not any(item.startswith("Brick") for item in got)


def test_crossing_walls_count_the_crossing_once():
    plan = box_plan()
    floor = plan["floors"][0]
    floor["rooms"] = [
        {"id": "a", "type": "living", "polygon": [[0, 0], [2, 0], [2, 1.5], [0, 1.5]]},
        {"id": "b", "type": "kitchen", "polygon": [[2, 0], [4, 0], [4, 1.5], [2, 1.5]]},
        {"id": "c", "type": "bedroom", "polygon": [[0, 1.5], [2, 1.5], [2, 3], [0, 3]]},
        {"id": "d", "type": "bedroom", "polygon": [[2, 1.5], [4, 1.5], [4, 3], [2, 3]]},
    ]
    floor["walls"] += [wall("wh", (0, 1.5), (4, 1.5), 0.115), wall("wv", (2, 0), (2, 3), 0.115)]
    floor["openings"] = [
        {
            "id": "e",
            "wall": "ws",
            "type": "door",
            "offset": 0.5,
            "width": 0.9,
            "sill": 0,
            "head": 2.1,
        },
        {
            "id": "ab",
            "wall": "wv",
            "type": "door",
            "offset": 0.3,
            "width": 0.8,
            "sill": 0,
            "head": 2.1,
        },
        {
            "id": "ac",
            "wall": "wh",
            "type": "door",
            "offset": 0.5,
            "width": 0.8,
            "sill": 0,
            "head": 2.1,
        },
        {
            "id": "cd",
            "wall": "wv",
            "type": "door",
            "offset": 2.0,
            "width": 0.8,
            "sill": 0,
            "head": 2.1,
        },
    ]
    (f,) = boq.measure(plan)
    # clear lengths 3.77 + 2.77, less the 115 x 115 square where they cross
    assert f.masonry_area_by_thickness[0.115] == pytest.approx(6.54 * 0.115 - 0.115**2)
    assert f.masonry_area_by_thickness[0.23] == pytest.approx(14 * 0.23)


def test_outer_wall_split_into_two_thicknesses():
    plan = box_plan()
    floor = plan["floors"][0]
    floor["walls"][0:1] = [wall("ws1", (0, 0), (2, 0)), wall("ws2", (2, 0), (4, 0), 0.115)]
    floor["openings"] = [
        {
            "id": "d",
            "wall": "ws2",
            "type": "door",
            "offset": 0.5,
            "width": 1,
            "sill": 0,
            "head": 2.1,
        }
    ]
    (f,) = boq.measure(plan)
    # the thin piece runs from x = 2 (no stretch: in line with ws1) to the east wall's inner face
    assert f.masonry_area_by_thickness[0.115] == pytest.approx((3.885 - 2) * 0.115)
    # its door is in an outer wall: one face outside, one inside
    assert f.external_opening_area == pytest.approx(2.1)
    assert f.internal_opening_area == pytest.approx(2.1)


def test_openings_above_the_wall_height_are_clipped():
    plan = box_plan()
    win = plan["floors"][0]["openings"][1]
    win.update(sill=2.0, head=3.0)  # head above the 2.85 m clear height
    (f,) = boq.measure(plan)
    assert boq.opening_face_area(win) == pytest.approx(1.2 * (H - 2.0))
    door_lintel = 1.3 * 0.15 * 0.23
    assert f.lintel_volume_by_thickness[0.23] == pytest.approx(door_lintel)  # no room above
    win.update(sill=2.9, head=3.0)
    assert boq.opening_face_area(win) == 0


def test_diagonal_wall_plan_measures_without_error():
    plan = {
        "units": "m",
        "floors": [
            {
                "level": 0,
                "rooms": [{"id": "r", "type": "living", "polygon": [[0, 0], [4, 0], [0, 3]]}],
                "walls": [
                    wall("a", (0, 0), (4, 0)),
                    wall("b", (4, 0), (0, 3)),
                    wall("c", (0, 3), (0, 0)),
                ],
                "openings": [
                    {
                        "id": "d",
                        "wall": "a",
                        "type": "door",
                        "offset": 1,
                        "width": 0.9,
                        "sill": 0,
                        "head": 2.1,
                    }
                ],
                "columns": [],
            }
        ],
    }
    (f,) = boq.measure(plan)
    # centre-line 4 + 5 + 3 = 12 m; square-junction assumption: within a few cm² of exact
    assert f.masonry_area_by_thickness[0.23] == pytest.approx(12 * 0.23, abs=0.05)
    assert f.external_face_length > f.internal_face_length > 0


def test_openings_and_lintels_against_a_column_are_not_deducted_twice():
    plan = box_plan(columns=True)
    plan["floors"][0]["openings"][0]["offset"] = 0.05  # door 0.05..1.05 m, column c0 to 0.115
    (f,) = boq.measure(plan)
    door, window = 2.1 * 0.23 * (1 - 0.065), 1.44 * 0.23
    assert f.opening_volume_by_thickness[0.23] == pytest.approx(door + window)
    # door lintel 0..1.2 m (bearing cut at the wall start), 0.115 of it inside c0
    assert f.lintel_volume_by_thickness[0.23] == pytest.approx((1.085 + 1.5) * 0.15 * 0.23)


@pytest.mark.parametrize("kind", ["Toilet", "attached_toilet", "common bath", "toilet-bath"])
def test_wet_rooms_are_found_by_any_word_of_their_type(kind):
    plan = two_room_plan()
    plan["floors"][0]["rooms"][1]["type"] = kind
    (f,) = boq.measure(plan)
    assert f.floor_area_wet == pytest.approx((3 - 0.115 / 2 - 0.115) * (3 - 0.23))
    assert not boq.is_wet("bedroom")
    assert not boq.is_wet("dining")
