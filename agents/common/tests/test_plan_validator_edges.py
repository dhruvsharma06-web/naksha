"""Edge-case regression tests for the plan_json validator (F1.1)."""

from __future__ import annotations

import copy
import json
import math
from functools import cache
from pathlib import Path

import pytest

from agents.common.plan_validator import main, validate_plan

ROOT = Path(__file__).resolve().parents[3]
FIXTURES = ROOT / "fixtures"


@cache
def _load(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def plan(name: str) -> dict:
    """A fresh, mutable copy of a fixture plan."""
    return copy.deepcopy(_load(name))


def floor(p: dict, level: int) -> dict:
    return next(f for f in p["floors"] if f["level"] == level)


def element(fl: dict, kind: str, eid: str) -> dict:
    return next(e for e in fl[kind] if e["id"] == eid)


def remove(fl: dict, kind: str, eid: str) -> None:
    fl[kind] = [e for e in fl[kind] if e["id"] != eid]


def unreachable(result) -> set[str]:
    return {i.element_ids[0] for i in result.errors if i.code == "room_unreachable"}


def room(rid: str, poly: list[list[float]], rtype: str = "room") -> dict:
    return {"id": rid, "type": rtype, "polygon": poly}


def wall(wid: str, a: list[float], b: list[float], t: float) -> dict:
    return {"id": wid, "from": a, "to": b, "thickness": t}


def door(did: str, wid: str, offset: float, width: float) -> dict:
    return {
        "id": did,
        "wall": wid,
        "type": "door",
        "offset": offset,
        "width": width,
        "sill": 0,
        "head": 2.1,
    }


def one_floor(fl: dict) -> dict:
    return {"units": "m", "floors": [{"level": 0, "columns": [], **fl}]}


# ---------------------------------------------------------------------------
# 1-2. doors into missing rooms


def test_door_into_missing_room_is_not_an_entrance():
    p = plan("plan_g1_villa.json")
    fl = floor(p, 0)
    remove(fl, "rooms", "g0_kitchen")
    remove(fl, "openings", "g0_d_entrance")
    result = validate_plan(p)
    assert "door_to_unmodelled_space" in result.codes()
    assert "no_entrance" in result.codes()
    bad = [i for i in result.errors if i.code == "door_to_unmodelled_space"]
    assert [i.element_ids for i in bad] == [("g0_d_kitchen",)]


def test_missing_kitchen_flags_only_its_door():
    p = plan("plan_g1_villa.json")
    remove(floor(p, 0), "rooms", "g0_kitchen")
    result = validate_plan(p)
    assert result.codes() == ["door_to_unmodelled_space"]
    assert result.errors[0].element_ids == ("g0_d_kitchen",)
    assert unreachable(result) == set()


# ---------------------------------------------------------------------------
# 3. float noise on a shared open edge


def _shift_stairs(x: float) -> dict:
    p = plan("plan_g1_villa.json")
    poly = element(floor(p, 0), "rooms", "g0_stairs")["polygon"]
    for pt in poly:
        if pt[0] == 6:
            pt[0] = x
    return p


@pytest.mark.parametrize("x", [6.0000001, 6.0005, 6.005])
def test_float_noise_within_snap_still_joins_open_edge(x):
    result = validate_plan(_shift_stairs(x))
    assert result.errors == []


def test_five_centimetre_gap_does_not_join_open_edge():
    result = validate_plan(_shift_stairs(6.05))
    assert not result.ok
    assert "g0_stairs" in unreachable(result)


# ---------------------------------------------------------------------------
# 4. stair type spelling


@pytest.mark.parametrize(
    ("lower", "upper"),
    [("Stairs ", "STAIRCASE"), ("  Stair", "stairs"), ("STAIRS", " Staircase  ")],
)
def test_stair_type_case_and_spaces_are_ignored(lower, upper):
    p = plan("plan_g1_villa.json")
    element(floor(p, 0), "rooms", "g0_stairs")["type"] = lower
    element(floor(p, 1), "rooms", "g1_stairs")["type"] = upper
    result = validate_plan(p)
    assert result.errors == []


# ---------------------------------------------------------------------------
# 5. levels


def test_villa_upper_floor_relabelled_level_3_is_a_gap():
    p = plan("plan_g1_villa.json")
    p["floors"][1]["level"] = 3
    assert "level_gap" in validate_plan(p).codes()


def test_single_floor_labelled_level_1_is_a_gap():
    p = plan("plan_2bhk.json")
    p["floors"][0]["level"] = 1
    assert "level_gap" in validate_plan(p).codes()


# ---------------------------------------------------------------------------
# 6. non-finite and huge numbers


def _set_thickness(p: dict, v) -> None:
    floor(p, 0)["walls"][0]["thickness"] = v


def _set_coord(p: dict, v) -> None:
    floor(p, 0)["rooms"][0]["polygon"][0][0] = v


@pytest.mark.parametrize("value", [math.nan, math.inf, -math.inf, 1e308])
@pytest.mark.parametrize("setter", [_set_thickness, _set_coord], ids=["thickness", "coordinate"])
def test_non_finite_or_huge_number_is_exactly_bad_number(setter, value):
    p = plan("plan_2bhk.json")
    setter(p, value)
    assert validate_plan(p).codes() == ["bad_number"]


@pytest.mark.parametrize("setter", [_set_thickness, _set_coord], ids=["thickness", "coordinate"])
def test_boolean_is_not_a_number_and_fails_the_schema(setter):
    p = plan("plan_2bhk.json")
    setter(p, True)
    assert set(validate_plan(p).codes()) == {"schema"}


# ---------------------------------------------------------------------------
# 7. size limits


def test_eleven_floors_is_too_large():
    p = {
        "units": "m",
        "floors": [
            {"level": i, "rooms": [], "walls": [], "openings": [], "columns": []} for i in range(11)
        ],
    }
    assert validate_plan(p).codes() == ["plan_too_large"]


def test_ten_floors_is_not_too_large():
    p = {
        "units": "m",
        "floors": [
            {"level": i, "rooms": [], "walls": [], "openings": [], "columns": []} for i in range(10)
        ],
    }
    assert "plan_too_large" not in validate_plan(p).codes()


def test_101_rooms_on_one_floor_is_too_large():
    rooms = [room(f"r{i}", [[i, 0], [i + 1, 0], [i + 1, 1]]) for i in range(101)]
    assert validate_plan(one_floor({"rooms": rooms, "walls": [], "openings": []})).codes() == [
        "plan_too_large"
    ]


def test_201_point_polygon_is_too_large():
    # a zigzag strip: only the point count matters, the schema accepts it
    pts = [[i * 0.01, 0.0 if i % 2 == 0 else 0.5] for i in range(201)]
    p = one_floor({"rooms": [room("r1", pts)], "walls": [], "openings": []})
    assert validate_plan(p).codes() == ["plan_too_large"]


# ---------------------------------------------------------------------------
# 8. geometry variety


def _l_plan(inset: bool) -> dict:
    """An L-shaped room and a rectangular room, a door between them and an entrance."""
    if inset:
        l_poly = [
            [0.115, 0.115],
            [5.9425, 0.115],
            [5.9425, 2.885],
            [2.885, 2.885],
            [2.885, 5.885],
            [0.115, 5.885],
        ]
        r_poly = [[6.0575, 0.115], [9.885, 0.115], [9.885, 2.885], [6.0575, 2.885]]
    else:
        l_poly = [[0, 0], [6, 0], [6, 3], [3, 3], [3, 6], [0, 6]]
        r_poly = [[6, 0], [10, 0], [10, 3], [6, 3]]
    return one_floor(
        {
            "rooms": [room("l_room", l_poly, "living"), room("r_room", r_poly, "bedroom")],
            "walls": [
                wall("w_s", [0, 0], [10, 0], 0.23),
                wall("w_e", [10, 0], [10, 3], 0.23),
                wall("w_n1", [10, 3], [3, 3], 0.23),
                wall("w_n2", [3, 3], [3, 6], 0.23),
                wall("w_n3", [3, 6], [0, 6], 0.23),
                wall("w_w", [0, 6], [0, 0], 0.23),
                wall("w_mid", [6, 0], [6, 3], 0.115),
            ],
            "openings": [door("d_entrance", "w_s", 1, 1), door("d_mid", "w_mid", 1, 0.9)],
        }
    )


def test_concave_l_room_with_door_and_entrance_is_valid():
    result = validate_plan(_l_plan(inset=False))
    assert result.errors == []
    assert result.warnings == []


def test_rooms_drawn_to_inner_wall_faces_are_valid():
    result = validate_plan(_l_plan(inset=True))
    assert result.errors == []
    assert result.warnings == []


def test_door_at_offset_zero_joins_two_rooms():
    p = one_floor(
        {
            "rooms": [
                room("a", [[0, 0], [4, 0], [4, 4], [0, 4]]),
                room("b", [[4, 0], [8, 0], [8, 4], [4, 4]]),
            ],
            "walls": [
                wall("w_s", [0, 0], [8, 0], 0.23),
                wall("w_e", [8, 0], [8, 4], 0.23),
                wall("w_n", [8, 4], [0, 4], 0.23),
                wall("w_w", [0, 4], [0, 0], 0.23),
                wall("w_mid", [4, 0], [4, 4], 0.115),
            ],
            "openings": [door("d_entrance", "w_s", 1, 1), door("d_mid", "w_mid", 0, 0.9)],
        }
    )
    result = validate_plan(p)
    assert result.errors == []
    assert result.warnings == []


# ---------------------------------------------------------------------------
# 9. unmodelled interior void


def test_unwalled_edges_facing_an_interior_void_are_errors():
    # 3x3 grid of 1 m cells; the centre cell (1,1) is missing. Only the outer boundary is walled.
    rooms = [
        room(f"c{i}{j}", [[i, j], [i + 1, j], [i + 1, j + 1], [i, j + 1]])
        for i in range(3)
        for j in range(3)
        if (i, j) != (1, 1)
    ]
    p = one_floor(
        {
            "rooms": rooms,
            "walls": [
                wall("w_s", [0, 0], [3, 0], 0.2),
                wall("w_e", [3, 0], [3, 3], 0.2),
                wall("w_n", [3, 3], [0, 3], 0.2),
                wall("w_w", [0, 3], [0, 0], 0.2),
            ],
            "openings": [door("d_entrance", "w_s", 0.1, 0.8)],
        }
    )
    result = validate_plan(p)
    assert set(result.codes()) == {"open_edge_to_unmodelled_space"}
    assert {i.element_ids[0] for i in result.errors} == {"c10", "c01", "c21", "c12"}


# ---------------------------------------------------------------------------
# 10. CLI


def test_cli_rejects_nan_in_the_file(tmp_path, capsys):
    f = tmp_path / "nan.json"
    f.write_text('{"units": "m", "floors": NaN}', encoding="utf-8")
    assert main([str(f)]) == 1
    assert "unreadable" in capsys.readouterr().out
