"""Compliance check tests. Expected numbers are worked out by hand from the plans below.

A box room w x d is drawn to wall centre-lines with 230 mm walls, so it is (w - 0.23) x (d - 0.23)
inside its walls.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from agents.compliance import checks
from agents.compliance.rules import RULES, SEVERITIES
from agents.cost.boq import InvalidPlan

FIXTURES = Path(__file__).resolve().parents[3] / "fixtures"


def load(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def op(oid, wall, kind, offset, width, sill=None, head=2.1):
    sill = (0.0 if kind == "door" else 0.9) if sill is None else sill
    return {
        "id": oid,
        "wall": wall,
        "type": kind,
        "offset": offset,
        "width": width,
        "sill": sill,
        "head": head,
    }


def box(room_type="living", w=4.0, d=3.0, openings=None, inner_faces=False) -> dict:
    """One room, four 230 mm walls. Default: 1 m door in the south wall, 1.2 m window north."""
    if openings is None:
        openings = [op("d", "ws", "door", 1, 1.0), op("win", "wn", "window", 1.5, 1.2)]
    h = 0.115 if inner_faces else 0.0
    polygon = [[h, h], [w - h, h], [w - h, d - h], [h, d - h]]
    return {
        "units": "m",
        "floors": [
            {
                "level": 0,
                "rooms": [{"id": "r", "type": room_type, "polygon": polygon}],
                "walls": [
                    {"id": "ws", "from": [0, 0], "to": [w, 0], "thickness": 0.23},
                    {"id": "we", "from": [w, 0], "to": [w, d], "thickness": 0.23},
                    {"id": "wn", "from": [w, d], "to": [0, d], "thickness": 0.23},
                    {"id": "ww", "from": [0, d], "to": [0, 0], "thickness": 0.23},
                ],
                "openings": openings,
                "columns": [],
            }
        ],
    }


def two_rooms(type_a="bedroom", type_b="living", openings=None) -> dict:
    """6 x 3 m split at x = 3 by a 115 mm wall: room a west, room b east, entrance on the west."""
    if openings is None:
        openings = [op("entry", "ww", "door", 1, 1.0), op("d", "wi", "door", 1, 0.9)]
    return {
        "units": "m",
        "floors": [
            {
                "level": 0,
                "rooms": [
                    {"id": "a", "type": type_a, "polygon": [[0, 0], [3, 0], [3, 3], [0, 3]]},
                    {"id": "b", "type": type_b, "polygon": [[3, 0], [6, 0], [6, 3], [3, 3]]},
                ],
                "walls": [
                    {"id": "ws", "from": [0, 0], "to": [6, 0], "thickness": 0.23},
                    {"id": "we", "from": [6, 0], "to": [6, 3], "thickness": 0.23},
                    {"id": "wn", "from": [6, 3], "to": [0, 3], "thickness": 0.23},
                    {"id": "ww", "from": [0, 3], "to": [0, 0], "thickness": 0.23},
                    {"id": "wi", "from": [3, 0], "to": [3, 3], "thickness": 0.115},
                ],
                "openings": openings,
                "columns": [],
            }
        ],
    }


def by_rule(findings: list[dict], rule_id: str) -> list[dict]:
    rule = RULES[rule_id]
    return [
        f
        for f in findings
        if f["rule_source"] == rule.source.short and f["clause"] == rule.citation
    ]


CITATIONS = {(r.source.short, r.citation) for r in RULES.values()}


# ---------------------------------------------------------------------------
# every finding is cited and in the contract shape


@pytest.mark.parametrize("name", ["plan_2bhk.json", "plan_g1_villa.json"])
def test_fixture_findings_are_cited_and_in_contract_shape(name):
    plan = load(name)
    ids = {el["id"] for f in plan["floors"] for g in f.values() if isinstance(g, list) for el in g}
    findings = checks.check(plan)
    assert findings
    for f in findings:
        assert set(f) == {"rule_source", "clause", "severity", "message", "element_ids"}
        assert (f["rule_source"], f["clause"]) in CITATIONS  # no citation, no finding
        assert f["severity"] in SEVERITIES
        assert f["message"].strip()
        assert f["element_ids"] and set(f["element_ids"]) <= ids
    order = [SEVERITIES.index(f["severity"]) for f in findings]
    assert order == sorted(order)  # blocking, then warning, then info
    assert checks.check(plan) == findings  # deterministic


def test_2bhk_findings():
    findings = checks.check(load("plan_2bhk.json"))
    got = [(f["clause"], f["element_ids"][0]) for f in findings]
    assert got == [
        ("Regulation 40(1)(a), p. 244", "f0_living"),
        ("Regulation 40(1)(a), p. 244", "f0_bed1"),
        ("Regulation 40(1)(a), p. 244", "f0_bed2"),
        ("Regulation 37(3)(ii)(a), p. 226", "f0_toilet"),
        ("Regulation 40(1)(b), p. 244", "f0_store"),
        ('Section "Bedrooms", para. 1, p. 8', "f0_bed2"),
        ('Section "Entrance Gate and Main Door", paras. 1 and 6, p. 6', "f0_d_entrance"),
    ]
    # living: 5 x 5 m to centre-lines, clear 23.29 m² (as the BOQ measures it); window
    # 1.5 x 1.2 = 1.80 m² against 23.29 / 6 = 3.88 m²
    assert "1.80 m²" in findings[0]["message"]
    assert "23.29 m²" in findings[0]["message"]
    assert "3.88 m²" in findings[0]["message"]


# ---------------------------------------------------------------------------
# DCPR 2034


def test_habitable_light_is_one_sixth_of_the_clear_floor():
    # clear 3.77 x 2.77 = 10.44 m²; needs 1.74 m²; window 1.2 x 1.2 = 1.44 m²
    (f,) = by_rule(checks.check(box()), "dcpr-40-1-a-habitable-light")
    assert f["severity"] == "blocking"
    assert f["element_ids"] == ["r", "win"]
    for text in ("1.44 m²", "10.44 m²", "1.74 m²"):
        assert text in f["message"]
    wider = box(openings=[op("d", "ws", "door", 1, 1.0), op("win", "wn", "window", 1.5, 1.5)])
    assert by_rule(checks.check(wider), "dcpr-40-1-a-habitable-light") == []


def test_windows_to_another_room_do_not_light_a_room():
    plan = two_rooms(
        openings=[
            op("entry", "ww", "door", 1, 1.0),
            op("d", "wi", "door", 0.2, 0.9),
            op("inner", "wi", "window", 1.8, 0.9),
        ]
    )
    found = by_rule(checks.check(plan), "dcpr-40-1-a-habitable-light")
    assert {f["element_ids"][0] for f in found} == {"a", "b"}
    assert all("0.00 m² of windows" in f["message"] for f in found)


def test_a_window_on_a_balcony_counts_as_open_air():
    plan = box("living", 4, 3, [op("d", "ws", "door", 1, 1.0), op("win", "wn", "window", 1, 1.8)])
    floor = plan["floors"][0]
    floor["rooms"].append(
        {"id": "bal", "type": "balcony", "polygon": [[0, 3], [4, 3], [4, 4.2], [0, 4.2]]}
    )
    assert by_rule(checks.check(plan), "dcpr-40-1-a-habitable-light") == []  # 2.16 >= 1.74
    floor["rooms"][1]["type"] = "study"  # now the window opens into another room
    found = by_rule(checks.check(plan), "dcpr-40-1-a-habitable-light")
    assert [f["element_ids"] for f in found] == [["r"], ["bal"]]  # the study has none either


def test_habitable_room_needs_one_opening_of_1_m2():
    # clear 2.97 x 2.77 = 8.23 m², needs 1.37 m²: two 0.8 x 1.2 windows give 1.92 m², but the
    # largest is 0.96 m²
    plan = box(
        "bedroom",
        3.2,
        3,
        [
            op("d", "ws", "door", 1, 1.0),
            op("w1", "wn", "window", 0.2, 0.8),
            op("w2", "wn", "window", 1.5, 0.8),
        ],
    )
    findings = checks.check(plan)
    assert by_rule(findings, "dcpr-40-1-a-habitable-light") == []
    (f,) = by_rule(findings, "dcpr-40-1-b-min-opening")
    assert "0.96 m²" in f["message"]
    assert f["element_ids"] == ["r", "w1", "w2"]


def test_habitable_room_width():
    # 2.6 m to centre-lines -> 2.37 m clear
    (f,) = by_rule(checks.check(box("bedroom", 4, 2.6)), "dcpr-37-2-t14-habitable-width")
    assert f["severity"] == "blocking"
    assert "2.37 m wide" in f["message"]
    assert "2.40 m" in f["message"]
    assert by_rule(checks.check(box("bedroom", 4, 2.65)), "dcpr-37-2-t14-habitable-width") == []


def test_rooms_drawn_to_inner_faces_measure_the_same():
    centre = checks.check(box())
    inner = checks.check(box(inner_faces=True))
    assert [f["message"] for f in inner] == [f["message"] for f in centre]


def test_kitchen_width_depends_on_the_tenement():
    assert checks.kitchen_width_rule(1) == "dcpr-37-2-t14-kitchen-width-one-room"
    assert checks.kitchen_width_rule(2) == "dcpr-37-2-t14-kitchen-width"
    # only a kitchen: a one-room kitchen tenement, 2.1 m; 2.3 m -> 2.07 m clear
    (f,) = by_rule(checks.check(box("kitchen", 4, 2.3)), "dcpr-37-2-t14-kitchen-width-one-room")
    assert "2.07 m wide" in f["message"]
    assert "2.10 m" in f["message"]
    # with two habitable rooms the kitchen needs 1.8 m: 2.3 m (2.07 clear) passes
    plan = load("plan_2bhk.json")
    assert by_rule(checks.check(plan), "dcpr-37-2-t14-kitchen-width") == []


def test_kitchen_needs_a_1_m2_window():
    small = [op("d", "ws", "door", 1, 1.0), op("win", "wn", "window", 1.5, 0.8)]
    (f,) = by_rule(checks.check(box("kitchen", openings=small)), "dcpr-37-2-iv-c-kitchen-window")
    assert f["severity"] == "warning"
    assert "0.96 m²" in f["message"]
    assert by_rule(checks.check(box("kitchen")), "dcpr-37-2-iv-c-kitchen-window") == []


TOILET_OPENINGS = [op("d", "ws", "door", 0.3, 0.75), op("v", "wn", "window", 0.4, 0.6, 1.5)]


def test_toilet_bathroom_and_wc_sizes():
    # 1.6 x 1.3 to centre-lines -> 1.37 x 1.07 = 1.47 m² clear
    (f,) = by_rule(checks.check(box("toilet", 1.6, 1.3, TOILET_OPENINGS)), "dcpr-37-2-t14-bath-wc")
    assert "1.47 m² (at least 2.20 m²)" in f["message"]
    assert "1.07 m wide (at least 1.10 m)" in f["message"]
    assert "a WC alone needs 1.10 m² and 0.90 m" in f["message"]
    (f,) = by_rule(
        checks.check(box("bathroom", 1.6, 1.3, TOILET_OPENINGS)), "dcpr-37-2-t14-bathroom"
    )
    assert "1.47 m² (at least 1.50 m²)" in f["message"]
    assert by_rule(checks.check(box("WC", 1.6, 1.3, TOILET_OPENINGS)), "dcpr-37-2-t14-wc") == []


def test_bath_and_wc_need_an_opening_to_open_air():
    rule = "dcpr-37-3-ii-a-bath-wc-ventilation"
    door = [op("d", "ws", "door", 0.3, 0.75)]
    (f,) = by_rule(checks.check(box("attached_toilet", 1.6, 2.0, door)), rule)
    assert f["severity"] == "warning"
    tiny = [*door, op("v", "wn", "window", 0.4, 0.25, 1.6, 2.1)]  # 0.125 m², 0.25 m wide
    assert len(by_rule(checks.check(box("toilet", 1.6, 2.0, tiny)), rule)) == 1
    narrow_ok = [*door, op("v", "wn", "window", 0.4, 0.3, 1.6, 2.1)]  # 0.3 m wide is enough
    assert by_rule(checks.check(box("toilet", 1.6, 2.0, narrow_ok)), rule) == []


def test_store_needs_a_vent_with_one_side_of_0_3_m():
    rule = "dcpr-40-1-b-min-opening"
    door = [op("d", "ws", "door", 0.5, 0.8)]
    assert len(by_rule(checks.check(box("store", 2, 2, door)), rule)) == 1
    slot = [*door, op("v", "wn", "window", 0.3, 1.0, 1.85, 2.1)]  # 0.25 m², 0.25 m high
    assert len(by_rule(checks.check(box("store", 2, 2, slot)), rule)) == 1
    vent = [*door, op("v", "wn", "window", 0.3, 0.6, 1.5, 2.1)]  # 0.36 m², 0.6 x 0.6
    assert by_rule(checks.check(box("store", 2, 2, vent)), rule) == []


def test_door_width_and_height():
    width = "dcpr-37-14-i-door-width"
    narrow = [op("d", "ws", "door", 1, 0.8), op("win", "wn", "window", 1.5, 1.2)]
    (f,) = by_rule(checks.check(box("living", openings=narrow)), width)
    assert "0.80 m wide; it must be at least 0.90 m" in f["message"]
    assert f["element_ids"] == ["d", "r"]
    # doors to stores, bathrooms and WCs may be 0.7 m
    assert by_rule(checks.check(box("store", openings=narrow)), width) == []
    tight = [op("d", "ws", "door", 1, 0.65)]
    (f,) = by_rule(checks.check(box("store", openings=tight)), width)
    assert "at least 0.70 m" in f["message"]
    low = [op("d", "ws", "door", 1, 1.0, 0, 1.9), op("win", "wn", "window", 1.5, 1.2)]
    (f,) = by_rule(checks.check(box("living", openings=low)), "dcpr-37-14-ii-door-height")
    assert "1.90 m high" in f["message"]


def test_internal_stair_width():
    # a stair room 1.0 m wide to centre-lines is 0.77 m inside its walls
    plan = box("stairs", 1.0, 3, [op("d", "ws", "door", 0.1, 0.8)])
    (f,) = by_rule(checks.check(plan), "dcpr-37-15-t16-internal-stair-width")
    assert "0.77 m wide" in f["message"]
    assert "0.90 m" in f["message"]


def test_no_bathroom_or_wc_over_a_kitchen():
    villa = load("plan_g1_villa.json")
    villa["floors"][1]["rooms"][1]["type"] = "attached toilet"  # g1_master_bed, over g0_kitchen
    (f,) = by_rule(checks.check(villa), "dcpr-37-3-ii-b-wc-over-kitchen")
    assert f["severity"] == "blocking"
    assert f["element_ids"] == ["g1_master_bed", "g0_kitchen"]


# ---------------------------------------------------------------------------
# Vastu


def test_toilet_above_or_below_worship():
    villa = load("plan_g1_villa.json")
    bed3 = next(r for r in villa["floors"][1]["rooms"] if r["id"] == "g1_bed3")
    bed3["type"] = "toilet"  # over g0_puja
    (f,) = by_rule(checks.check(villa), "vastu-toilet-worship-stack")
    assert f["severity"] == "warning"
    assert f["element_ids"] == ["g1_bed3", "g0_puja"]
    assert "above" in f["message"]
    bed3["type"] = "puja"  # now a worship room upstairs, over g0_toilet
    findings = checks.check(villa)
    (f,) = by_rule(findings, "vastu-toilet-worship-stack")
    assert f["element_ids"] == ["g0_toilet", "g1_bed3"]
    assert "below" in f["message"]
    (f,) = by_rule(findings, "vastu-worship-ground-floor")
    assert f["element_ids"] == ["g1_bed3"]


def test_kitchen_zones():
    plan = load("plan_2bhk.json")
    rooms = {r["id"]: r for r in plan["floors"][0]["rooms"]}
    assert by_rule(checks.check(plan), "vastu-kitchen-zone") == []  # south-east
    swapped = copy.deepcopy(plan)
    swapped["floors"][0]["rooms"][1]["type"] = "bedroom"
    next(r for r in swapped["floors"][0]["rooms"] if r["id"] == "f0_bed2")["type"] = "kitchen"
    (f,) = by_rule(checks.check(swapped), "vastu-kitchen-zone")
    assert (f["severity"], f["element_ids"]) == ("warning", ["f0_bed2"])
    assert "northeast" in f["message"]
    rooms["f0_kitchen"]["type"] = "store"
    rooms["f0_passage"]["type"] = "kitchen"  # centre of the house: not forbidden, not preferred
    (f,) = by_rule(checks.check(plan), "vastu-kitchen-zone")
    assert f["severity"] == "info"
    assert "prefers a kitchen in the southeast (or northwest)" in f["message"]


def test_kitchen_next_to_a_toilet():
    plan = load("plan_2bhk.json")
    plan["floors"][0]["rooms"][0]["type"] = "toilet"  # f0_living shares a wall with f0_kitchen
    (f,) = by_rule(checks.check(plan), "vastu-kitchen-toilet")
    assert f["element_ids"] == ["f0_kitchen", "f0_living"]


def test_main_door_side_uses_the_widest_entrance():
    south = checks.check(box())
    (f,) = by_rule(south, "vastu-main-door-side")
    assert "south" in f["message"]
    north = [op("d", "wn", "door", 1, 1.0), op("win", "ws", "window", 1.5, 1.2)]
    assert by_rule(checks.check(box(openings=north)), "vastu-main-door-side") == []
    # a wide north door is the main door; a narrow south door is a back door
    both = [*north, op("back", "ws", "door", 0.2, 0.9)]
    assert by_rule(checks.check(box(openings=both)), "vastu-main-door-side") == []


def test_a_door_to_a_porch_is_an_entrance():
    plan = box("living", 4, 3, [op("d", "wn", "door", 1, 1.0), op("win", "we", "window", 1, 1.5)])
    plan["floors"][0]["rooms"].append(
        {"id": "porch", "type": "porch", "polygon": [[0, -1.5], [4, -1.5], [4, 0], [0, 0]]}
    )
    plan["floors"][0]["openings"][0] = op("d", "ws", "door", 1, 1.0)  # living -> porch, south
    (f,) = by_rule(checks.check(plan), "vastu-main-door-side")
    assert f["element_ids"] == ["d"]


def test_zone_grid():
    g = checks.Grid(0, 0, 9, 9)
    assert g.zone(0.5, 0.5) == "SW"
    assert g.zone(4.5, 4.5) == "C"
    assert g.zone(8.9, 8.9) == "NE"
    assert g.zone(9, 9) == "NE"  # the far edge stays in the grid
    assert g.zone(4.5, 8) == "N"


# ---------------------------------------------------------------------------
# helpers and input


@pytest.mark.parametrize(
    ("room_type", "kind"),
    [
        ("attached_toilet", "bath_wc"),
        ("Toilet-Bath", "bath_wc"),
        ("common bath", "bath"),
        ("WC", "wc"),
        ("Kitchen", "kitchen"),
        ("family_lounge", "habitable"),
        ("master bedroom", "habitable"),
        ("puja", "worship"),
        ("Staircase", "stairs"),
        ("balcony", "open_air"),
        ("store", "store"),
        ("passage", "other"),
    ],
)
def test_room_kinds(room_type, kind):
    assert checks.room_kind(room_type) == kind


def test_invalid_plan_is_rejected():
    plan = box()
    plan["floors"][0]["openings"][0]["wall"] = "nope"
    with pytest.raises(InvalidPlan):
        checks.check(plan)


def test_rules_checked_lists_every_rule_with_its_citation():
    listed = checks.rules_checked()
    assert {r["id"] for r in listed} == set(RULES)
    assert all(r["rule_source"] and r["clause"] for r in listed)
