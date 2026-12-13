"""Site Watch compare: plan vs measured element -> deviation, inconclusive or within policy."""

from __future__ import annotations

import copy
import json
import math
from pathlib import Path

import pytest

from agents.common.plan_validator import validate_plan
from agents.site_watch.compare import (
    OPENING,
    SEVERITY_POLICY,
    STRUCTURE,
    BadObservation,
    compare,
    plan_elements,
)
from contracts.validation import response_validator

ROOT = Path(__file__).resolve().parents[3]
PLAN = json.loads((ROOT / "fixtures" / "plan_2bhk.json").read_text(encoding="utf-8"))
VILLA = json.loads((ROOT / "fixtures" / "plan_g1_villa.json").read_text(encoding="utf-8"))

# In plan_2bhk: door f0_d_bed1 offset 2.8 width 0.9 sill 0 head 2.1; window f0_win_bed1
# offset 6.5 width 1.5 sill 0.9 head 2.1; column f0_c3 at [9, 0]; wall f0_w_s (0,0)->(9,0) 0.23.


def test_fixture_plans_are_valid_and_indexed():
    for plan in (PLAN, VILLA):
        assert validate_plan(plan).ok
        index = plan_elements(plan)
        kinds = {k for k, _ in index.values()}
        assert kinds == {"wall", "opening", "column"}
    assert plan_elements(PLAN)["f0_c3"][0] == "column"


def test_deviation_has_the_contract_shape():
    c = compare(PLAN, "pho_1", "f0_d_bed1", {"offset_m": 2.92, "width_m": 0.9}, 1.0)
    assert c.verdict == "deviation"
    d = c.deviation
    assert d == {
        "photo_id": "pho_1",
        "element_id": "f0_d_bed1",
        "expected": {"offset_m": 2.8, "width_m": 0.9},
        "observed": {"offset_m": 2.92, "width_m": 0.9},
        "offset_cm": 12.0,
        "severity": "fix_this_week",
        "status": "open",
    }
    response_validator("/projects/{id}/deviations", "get", 200).validate([d])


@pytest.mark.parametrize(
    ("element", "measured", "severity", "offset"),
    [
        # Openings: note >= 1, fix_this_week >= 5, stop_work >= 15 (after the 1 cm uncertainty).
        ("f0_win_bed1", {"sill_m": 0.88}, "note", 2.0),  # 2 - 1 = 1
        ("f0_win_bed1", {"sill_m": 0.84}, "fix_this_week", 6.0),
        ("f0_win_bed1", {"width_m": 1.34}, "stop_work", 16.0),
        ("f0_win_bed1", {"offset_m": 6.5, "head_m": 2.1}, "within_policy", 0.0),
        # Structure: note >= 1, fix_this_week >= 2.5, stop_work >= 5.
        ("f0_c3", {"at_m": [9.0, 0.35]}, "stop_work", 35.0),
        ("f0_c3", {"at_m": [9.03, 0.0]}, "note", 3.0),  # 3 - 1 = 2
        ("f0_c3", {"at_m": [9.03, 0.04]}, "fix_this_week", 5.0),  # 5 - 1 = 4
        ("f0_w_s", {"thickness_m": 0.17}, "stop_work", 6.0),
    ],
)
def test_severity_follows_the_policy_after_uncertainty(element, measured, severity, offset):
    c = compare(PLAN, "pho_1", element, measured, 1.0)
    assert c.offset_cm == pytest.approx(offset)
    if severity == "within_policy":
        assert (c.verdict, c.deviation) == ("within_policy", None)
    else:
        assert c.verdict == "deviation"
        assert c.deviation["severity"] == severity


def test_note_inconclusive_and_within_policy_boundaries():
    # Difference 2 cm, uncertainty 1: low bound 1 reaches the note threshold.
    assert compare(PLAN, "p", "f0_win_bed1", {"sill_m": 0.88}, 1.0).deviation["severity"] == "note"
    # Difference 1.5, uncertainty 1: 0.5 .. 2.5 straddles the note threshold -> inconclusive.
    c = compare(PLAN, "p", "f0_win_bed1", {"sill_m": 0.885}, 1.0)
    assert (c.verdict, c.deviation, c.could_be) == ("inconclusive", None, "note")
    # Difference 0, uncertainty 0.5: 0.5 < 1 -> within policy, nothing to report.
    c = compare(PLAN, "p", "f0_win_bed1", {"sill_m": 0.9}, 0.5)
    assert (c.verdict, c.deviation, c.could_be) == ("within_policy", None, None)
    # The far end must pass a threshold, not touch it: 0 +- 1 cm cannot be over 1 cm.
    c = compare(PLAN, "p", "f0_win_bed1", {"sill_m": 0.9}, 1.0)
    assert (c.verdict, c.could_be) == ("within_policy", None)
    c = compare(PLAN, "p", "f0_win_bed1", {"sill_m": 0.899}, 1.0)
    assert (c.verdict, c.could_be) == ("inconclusive", "note")


def test_a_poor_photo_never_raises_an_alarm_it_cannot_support():
    # 20 cm off a column but measured +-20 cm: could be fine, could be stop_work.
    c = compare(PLAN, "p", "f0_c3", {"at_m": [9.0, 0.2]}, 20.0)
    assert c.verdict == "inconclusive"
    assert c.deviation is None
    assert c.could_be == "stop_work"
    # 10 cm off measured +-4: at least 6 (stop_work) for structure.
    c = compare(PLAN, "p", "f0_c3", {"at_m": [9.0, 0.1]}, 4.0)
    assert c.deviation["severity"] == "stop_work"
    assert c.could_be is None


def test_could_be_names_a_higher_severity_a_closer_photo_might_show():
    c = compare(PLAN, "p", "f0_d_bed1", {"offset_m": 2.92}, 4.0)  # 12 -> 8..16
    assert c.deviation["severity"] == "fix_this_week"
    assert c.could_be == "stop_work"


def test_the_worst_quantity_decides():
    c = compare(PLAN, "p", "f0_d_bed1", {"offset_m": 2.8, "width_m": 0.7, "head_m": 2.11}, 0.0)
    assert c.differences_cm == {"head_m": 1.0, "offset_m": 0.0, "width_m": 20.0}
    assert c.offset_cm == 20.0
    assert c.deviation["severity"] == "stop_work"


def test_column_offset_is_the_distance_not_one_axis():
    c = compare(PLAN, "p", "f0_c3", {"at_m": [9.03, 0.04]}, 0.0)
    assert c.offset_cm == pytest.approx(5.0)


def test_wall_ends_named_the_other_way_round_are_not_an_alarm():
    straight = compare(PLAN, "p", "f0_w_s", {"from_m": [0, 0], "to_m": [9, 0]}, 0.0)
    swapped = compare(PLAN, "p", "f0_w_s", {"from_m": [9, 0], "to_m": [0, 0]}, 0.0)
    assert straight.verdict == swapped.verdict == "within_policy"
    one_end = compare(PLAN, "p", "f0_w_s", {"from_m": [9.0, 0.06]}, 0.0)
    assert one_end.offset_cm == pytest.approx(6.0)
    assert one_end.deviation["expected"] == {"from_m": [9.0, 0.0]}
    moved = compare(PLAN, "p", "f0_w_s", {"from_m": [9.0, 0.1], "to_m": [0.0, 0.1]}, 0.0)
    assert moved.offset_cm == pytest.approx(10.0)
    assert moved.deviation["severity"] == "stop_work"


def test_villa_upper_floor_elements_compare_too():
    index = plan_elements(VILLA)
    upper = [i for i, (k, el) in index.items() if k == "opening" and i.startswith("g1_")]
    assert upper
    el = index[upper[0]][1]
    c = compare(VILLA, "p", upper[0], {"width_m": el["width"] + 0.06}, 0.0)
    assert c.deviation["severity"] == "fix_this_week"


@pytest.mark.parametrize(
    ("element", "measured", "uncertainty", "message"),
    [
        ("nope", {"width_m": 1}, 1, "not in the plan"),
        (None, {"width_m": 1}, 1, "not in the plan"),
        ("f0_c3", {"width_m": 1}, 1, "no quantity"),
        ("f0_d_bed1", {"at_m": [1, 2]}, 1, "no quantity"),
        ("f0_d_bed1", {}, 1, "nothing was measured"),
        ("f0_d_bed1", None, 1, "nothing was measured"),
        ("f0_d_bed1", {"width_m": "0.9"}, 1, "number"),
        ("f0_d_bed1", {"width_m": True}, 1, "number"),
        ("f0_d_bed1", {"width_m": math.nan}, 1, "range"),
        ("f0_d_bed1", {"width_m": 1e9}, 1, "range"),
        ("f0_d_bed1", {"width_m": -0.1}, 1, "negative"),
        ("f0_c3", {"at_m": [1]}, 1, r"\[x, y\]"),
        ("f0_c3", {"at_m": [1, "2"]}, 1, "number"),
        ("f0_d_bed1", {"width_m": 1}, -1, "uncertainty"),
        ("f0_d_bed1", {"width_m": 1}, 51, "uncertainty"),
        ("f0_d_bed1", {"width_m": 1}, math.inf, "range"),
    ],
)
def test_bad_observations_are_refused(element, measured, uncertainty, message):
    with pytest.raises(BadObservation, match=message):
        compare(PLAN, "pho_1", element, measured, uncertainty)


@pytest.mark.parametrize("photo_id", ["", "a/b", "x" * 65, None, "pho 1"])
def test_photo_id_must_be_an_id(photo_id):
    with pytest.raises(BadObservation, match="photo_id"):
        compare(PLAN, photo_id, "f0_c3", {"at_m": [9, 0]}, 1.0)


def test_compare_does_not_change_the_plan():
    before = copy.deepcopy(PLAN)
    compare(PLAN, "p", "f0_w_s", {"from_m": [9, 0], "to_m": [0, 0]}, 0.0)
    assert before == PLAN


def test_policy_is_ordered_and_covers_every_kind():
    assert set(SEVERITY_POLICY) == {"column", "wall", "opening"}
    for t in (STRUCTURE, OPENING):
        assert 0 < t.note < t.fix_this_week < t.stop_work
    assert STRUCTURE.stop_work < OPENING.stop_work  # structure escalates sooner
