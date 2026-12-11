"""Tests for the plan_json validator (F1.1)."""

from __future__ import annotations

import copy
import json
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


# ---------------------------------------------------------------------------
# fixtures and basic behaviour


@pytest.mark.parametrize("path", sorted(FIXTURES.glob("plan_*.json")), ids=lambda p: p.name)
def test_every_fixture_plan_is_valid_with_no_warnings(path):
    result = validate_plan(json.loads(path.read_text(encoding="utf-8")))
    assert result.errors == []
    assert result.warnings == []


def test_both_contract_fixtures_exist():
    assert (FIXTURES / "plan_2bhk.json").exists()
    assert (FIXTURES / "plan_g1_villa.json").exists()


def test_prd_example_has_no_entrance():
    # The PRD's one-room sample has only a window, so nobody can get in.
    prd = {
        "units": "m",
        "floors": [
            {
                "level": 0,
                "rooms": [
                    {"id": "r1", "type": "kitchen", "polygon": [[0, 0], [3, 0], [3, 3.6], [0, 3.6]]}
                ],
                "walls": [{"id": "w1", "from": [0, 0], "to": [3, 0], "thickness": 0.23}],
                "openings": [
                    {
                        "id": "o1",
                        "wall": "w1",
                        "type": "window",
                        "offset": 1.2,
                        "width": 1.2,
                        "sill": 0.9,
                        "head": 2.1,
                    }
                ],
                "columns": [{"id": "c1", "at": [0, 0], "size": [0.23, 0.38]}],
            }
        ],
    }
    result = validate_plan(prd)
    # Three sides are unwalled, so the room is open to the outside (with a warning).
    assert result.ok
    assert [w.code for w in result.warnings] == ["open_exterior_edge"]


@pytest.mark.parametrize("bad", [None, "plan", 42, [], {}])
def test_garbage_input_returns_schema_errors_without_raising(bad):
    result = validate_plan(bad)
    assert not result.ok
    assert set(result.codes()) == {"schema"}


def test_schema_failure_skips_semantic_checks():
    p = plan("plan_2bhk.json")
    p["units"] = "ft"
    assert set(validate_plan(p).codes()) == {"schema"}


# ---------------------------------------------------------------------------
# ids and levels


def test_duplicate_id_is_an_error():
    p = plan("plan_2bhk.json")
    element(floor(p, 0), "rooms", "f0_bed2")["id"] = "f0_bed1"
    result = validate_plan(p)
    assert "duplicate_id" in result.codes()


def test_duplicate_id_across_floors_is_an_error():
    p = plan("plan_g1_villa.json")
    element(floor(p, 1), "columns", "g1_c1")["id"] = "g0_c1"
    assert "duplicate_id" in validate_plan(p).codes()


def test_duplicate_level_is_an_error():
    p = plan("plan_g1_villa.json")
    p["floors"][1]["level"] = 0
    assert "duplicate_level" in validate_plan(p).codes()


# ---------------------------------------------------------------------------
# geometry


def test_overlapping_rooms_are_an_error():
    p = plan("plan_2bhk.json")
    element(floor(p, 0), "rooms", "f0_kitchen")["polygon"] = [[4.5, 0], [9, 0], [9, 5], [4.5, 5]]
    result = validate_plan(p)
    overlaps = [i for i in result.errors if i.code == "rooms_overlap"]
    assert len(overlaps) == 1
    assert set(overlaps[0].element_ids) == {"f0_living", "f0_kitchen"}
    assert "2.500" in overlaps[0].message


def test_self_intersecting_room_is_an_error():
    p = plan("plan_2bhk.json")
    element(floor(p, 0), "rooms", "f0_living")["polygon"] = [[0, 0], [5, 5], [5, 0], [0, 5]]
    assert "room_polygon_invalid" in validate_plan(p).codes()


def test_zero_length_wall_is_an_error():
    p = plan("plan_2bhk.json")
    floor(p, 0)["walls"].append({"id": "f0_w_zero", "from": [1, 1], "to": [1, 1], "thickness": 0.1})
    assert "wall_zero_length" in validate_plan(p).codes()


def test_column_with_no_size_is_an_error():
    p = plan("plan_2bhk.json")
    element(floor(p, 0), "columns", "f0_c1")["size"] = [0, 0.38]
    assert "column_bad_size" in validate_plan(p).codes()


# ---------------------------------------------------------------------------
# openings


def test_opening_longer_than_its_wall_is_an_error():
    p = plan("plan_2bhk.json")
    element(floor(p, 0), "openings", "f0_d_store")["offset"] = 4.5  # 4.5 + 0.8 > 4.8 m
    result = validate_plan(p)
    assert "opening_outside_wall" in result.codes()
    assert unreachable(result) == {"f0_store"}  # the broken door no longer counts


def test_opening_on_missing_wall_is_an_error():
    p = plan("plan_2bhk.json")
    element(floor(p, 0), "openings", "f0_d_entrance")["wall"] = "f0_nope"
    result = validate_plan(p)
    assert "opening_wall_missing" in result.codes()
    assert "no_entrance" in result.codes()


def test_opening_on_a_wall_of_another_floor_is_an_error():
    p = plan("plan_g1_villa.json")
    element(floor(p, 1), "openings", "g1_d_bed2")["wall"] = "g0_w_mid"
    result = validate_plan(p)
    assert "opening_wall_missing" in result.codes()
    assert unreachable(result) == {"g1_bed2"}


def test_sill_at_or_above_head_is_an_error():
    p = plan("plan_2bhk.json")
    element(floor(p, 0), "openings", "f0_win_kitchen")["sill"] = 2.1
    assert "opening_sill_above_head" in validate_plan(p).codes()


def test_overlapping_openings_on_one_wall_are_an_error():
    p = plan("plan_2bhk.json")
    entrance = element(floor(p, 0), "openings", "f0_d_entrance")
    entrance["offset"], entrance["width"] = 6.0, 1.0  # 6.0-7.0 overlaps the window at 6.5-7.7
    result = validate_plan(p)
    overlaps = [i for i in result.errors if i.code == "openings_overlap"]
    assert len(overlaps) == 1
    assert set(overlaps[0].element_ids) == {"f0_d_entrance", "f0_win_kitchen"}


def test_openings_that_only_touch_are_fine():
    p = plan("plan_2bhk.json")
    entrance = element(floor(p, 0), "openings", "f0_d_entrance")
    entrance["offset"], entrance["width"] = 5.5, 1.0  # ends exactly where the window starts
    assert validate_plan(p).ok


# ---------------------------------------------------------------------------
# reachability


def test_removing_a_door_makes_rooms_behind_it_unreachable():
    p = plan("plan_2bhk.json")
    remove(floor(p, 0), "openings", "f0_d_bed2")
    # The store is only reached through bedroom 2, so it is cut off too.
    assert unreachable(validate_plan(p)) == {"f0_bed2", "f0_store"}


def test_open_plan_edge_connects_rooms():
    # Villa dining has no door: it is reached through the open edge with the living room.
    p = plan("plan_g1_villa.json")
    floor(p, 0)["walls"].append(
        {"id": "g0_w_living_dining", "from": [0, 6], "to": [4, 6], "thickness": 0.115}
    )
    assert unreachable(validate_plan(p)) == {"g0_dining"}


def test_upper_floor_without_stairs_is_unreachable():
    p = plan("plan_g1_villa.json")
    element(floor(p, 1), "rooms", "g1_stairs")["type"] = "landing"
    upper = {r["id"] for r in floor(p, 1)["rooms"]}
    assert unreachable(validate_plan(p)) == upper


def test_upper_floor_door_to_outside_is_not_an_entrance():
    p = plan("plan_g1_villa.json")
    remove(floor(p, 0), "openings", "g0_d_entrance")
    floor(p, 1)["openings"].append(
        {
            "id": "g1_d_balcony",
            "wall": "g1_w_s",
            "type": "door",
            "offset": 0.2,
            "width": 0.9,
            "sill": 0,
            "head": 2.1,
        }
    )
    assert "no_entrance" in validate_plan(p).codes()


def test_door_with_no_room_on_either_side_is_an_error():
    p = plan("plan_2bhk.json")
    fl = floor(p, 0)
    fl["walls"].append({"id": "f0_w_garden", "from": [20, 0], "to": [22, 0], "thickness": 0.115})
    fl["openings"].append(
        {
            "id": "f0_d_garden",
            "wall": "f0_w_garden",
            "type": "door",
            "offset": 0.5,
            "width": 0.9,
            "sill": 0,
            "head": 2.1,
        }
    )
    assert "door_not_in_room" in validate_plan(p).codes()


def test_door_inside_one_room_is_a_warning_only():
    p = plan("plan_2bhk.json")
    fl = floor(p, 0)
    fl["walls"].append({"id": "f0_w_screen", "from": [1, 1], "to": [1, 4], "thickness": 0.1})
    fl["openings"].append(
        {
            "id": "f0_d_screen",
            "wall": "f0_w_screen",
            "type": "door",
            "offset": 1.0,
            "width": 0.9,
            "sill": 0,
            "head": 2.1,
        }
    )
    result = validate_plan(p)
    assert result.ok
    assert [w.code for w in result.warnings] == ["door_inside_room"]


def test_missing_exterior_wall_is_a_warning_and_opens_the_house():
    p = plan("plan_2bhk.json")
    fl = floor(p, 0)
    remove(fl, "walls", "f0_w_w")
    remove(fl, "openings", "f0_win_living")
    remove(fl, "openings", "f0_d_entrance")
    result = validate_plan(p)
    assert result.ok  # reachable through the open west side
    open_rooms = {w.element_ids[0] for w in result.warnings if w.code == "open_exterior_edge"}
    assert open_rooms == {"f0_living", "f0_passage", "f0_bed1"}


# ---------------------------------------------------------------------------
# CLI


def test_cli_exit_codes(tmp_path, capsys):
    good = FIXTURES / "plan_2bhk.json"
    bad = tmp_path / "bad.json"
    broken = plan("plan_2bhk.json")
    remove(floor(broken, 0), "openings", "f0_d_bed2")
    bad.write_text(json.dumps(broken), encoding="utf-8")

    assert main([str(good)]) == 0
    assert main([str(bad)]) == 1
    assert "room_unreachable" in capsys.readouterr().out
    assert main([]) == 2
