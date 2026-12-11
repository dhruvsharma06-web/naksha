"""Room layout -> plan_json (S2.1): plans built from layouts pass the plan validator."""

from __future__ import annotations

import pytest
from shapely.geometry import LineString

from agents.architect import layout as L
from agents.architect.layout import LayoutError, compile_layout
from agents.architect.tests.layouts import g1, random_layout, two_bhk
from agents.common.plan_validator import validate_plan


def floor0(plan):
    return plan["floors"][0]


def walls_on(floor, axis, at):
    """Walls lying on the line y=at (axis "H") or x=at (axis "V")."""
    i = 1 if axis == "H" else 0
    return [w for w in floor["walls"] if w["from"][i] == at and w["to"][i] == at]


def problems(layout):
    with pytest.raises(LayoutError) as exc:
        compile_layout(layout)
    return exc.value.problems


# Valid layouts ------------------------------------------------------------------------------


@pytest.mark.parametrize("make", [two_bhk, g1])
def test_sample_layouts_become_valid_plans(make):
    plan = compile_layout(make()).plan
    result = validate_plan(plan)
    assert result.ok, result.errors
    assert plan["units"] == "m"


def test_random_layouts_always_become_valid_plans():
    used = 0
    for seed in range(300):
        layout = random_layout(seed)
        if layout is None:
            continue
        used += 1
        result = validate_plan(compile_layout(layout).plan)
        assert result.ok, (seed, [i.message for i in result.errors])
    assert used >= 150  # the generator must actually exercise the compiler


def test_ids_are_prefixed_by_floor_and_unique():
    plan = compile_layout(g1()).plan
    ids = [
        el["id"]
        for f in plan["floors"]
        for k in ("rooms", "walls", "openings", "columns")
        for el in f[k]
    ]
    assert len(ids) == len(set(ids))
    assert {r["id"] for r in plan["floors"][1]["rooms"]} == {
        "f1_lounge",
        "f1_stairs",
        "f1_master",
        "f1_bed2",
    }


def test_rooms_keep_their_rectangles_and_types():
    rooms = {r["id"]: r for r in floor0(compile_layout(two_bhk()).plan)["rooms"]}
    assert rooms["f0_kitchen"] == {
        "id": "f0_kitchen",
        "type": "kitchen",
        "polygon": [[4.5, 0.0], [7.5, 0.0], [7.5, 2.5], [4.5, 2.5]],
    }


def test_outer_walls_are_thick_inner_walls_thin_and_runs_merge():
    floor = floor0(compile_layout(two_bhk()).plan)
    south = walls_on(floor, "H", 0.0)
    assert len(south) == 1  # living and kitchen fronts merge into one wall
    assert south[0]["from"] == [0.0, 0.0] and south[0]["to"] == [7.5, 0.0]
    assert south[0]["thickness"] == L.EXTERIOR_WALL_M
    between = walls_on(floor, "V", 4.5)
    assert {w["thickness"] for w in between} == {L.INTERIOR_WALL_M}


def test_a_wall_splits_where_it_changes_from_inside_to_outside():
    layout = {
        "floors": [
            {
                "level": 0,
                "rooms": [
                    {"id": "a", "type": "living", "x": 0, "y": 0, "w": 6, "d": 3},
                    {"id": "b", "type": "bedroom", "x": 0, "y": 3, "w": 3, "d": 3},
                ],
                "doors": [{"between": ["a", "outside"], "side": "S"}, {"between": ["a", "b"]}],
            }
        ]
    }
    walls = walls_on(floor0(compile_layout(layout).plan), "H", 3.0)
    spans = sorted((w["from"][0], w["to"][0], w["thickness"]) for w in walls)
    assert spans == [(0.0, 3.0, L.INTERIOR_WALL_M), (3.0, 6.0, L.EXTERIOR_WALL_M)]


def test_open_rooms_have_no_wall_between_them():
    floor = floor0(compile_layout(g1()).plan)
    shared_edge = LineString([(5, 0), (5, 4)])
    assert not [
        w
        for w in walls_on(floor, "V", 5.0)
        if LineString([w["from"], w["to"]]).overlaps(shared_edge)
        or LineString([w["from"], w["to"]]).equals(shared_edge)
    ]


def test_doors_sit_on_the_shared_wall_with_margins():
    floor = floor0(compile_layout(two_bhk()).plan)
    walls = {w["id"]: w for w in floor["walls"]}
    for o in floor["openings"]:
        wall = walls[o["wall"]]
        length = LineString([wall["from"], wall["to"]]).length
        assert o["offset"] >= L.EDGE_MARGIN_M - 1e-9
        assert o["offset"] + o["width"] <= length - L.EDGE_MARGIN_M + 1e-9
    door = next(
        o for o in floor["openings"] if o["type"] == "door" and walls[o["wall"]]["from"][0] == 4.5
    )
    assert walls[door["wall"]]["thickness"] == L.INTERIOR_WALL_M  # living-kitchen


def test_default_sizes_by_room_and_door_kind():
    floor = floor0(compile_layout(two_bhk()).plan)
    walls = {w["id"]: w for w in floor["walls"]}
    by_kind = {}
    for o in floor["openings"]:
        by_kind.setdefault((o["type"], walls[o["wall"]]["thickness"]), set()).add(
            (o["width"], o["sill"], o["head"])
        )
    assert (1.0, 0, 2.1) in by_kind[("door", L.EXTERIOR_WALL_M)]  # entrance
    assert (0.75, 0, 2.1) in by_kind[("door", L.INTERIOR_WALL_M)]  # toilet door
    assert (0.9, 0, 2.1) in by_kind[("door", L.INTERIOR_WALL_M)]
    assert (0.6, 1.5, 2.1) in by_kind[("window", L.EXTERIOR_WALL_M)]  # toilet window
    assert (1.2, 0.9, 2.1) in by_kind[("window", L.EXTERIOR_WALL_M)]


def test_given_widths_are_used():
    floor = floor0(compile_layout(g1()).plan)
    assert sorted(o["width"] for o in floor["openings"] if o["type"] == "door")[:2] == [0.75, 0.8]
    assert 1.2 in {o["width"] for o in floor["openings"] if o["type"] == "door"}


def test_several_openings_on_one_side_do_not_overlap():
    layout = two_bhk()
    layout["floors"][0]["windows"] += [{"room": "living", "side": "S", "width": 0.9}]
    floor = floor0(compile_layout(layout).plan)
    result = validate_plan(compile_layout(layout).plan)
    assert result.ok, result.errors
    south = walls_on(floor, "H", 0.0)[0]["id"]
    spans = sorted(
        (o["offset"], o["offset"] + o["width"]) for o in floor["openings"] if o["wall"] == south
    )
    assert len(spans) == 3
    for (_, end), (start, _) in zip(spans, spans[1:], strict=False):
        assert start - end >= L.EDGE_MARGIN_M - 1e-9


def test_columns_at_every_room_corner():
    floor = floor0(compile_layout(two_bhk()).plan)
    at = {tuple(c["at"]) for c in floor["columns"]}
    assert {(0.0, 0.0), (7.5, 0.0), (7.5, 8.7), (0.0, 8.7), (4.5, 2.5)} <= at
    assert all(c["size"] == list(L.COLUMN_SIZE_M) for c in floor["columns"])


def test_coordinates_snap_to_a_centimetre():
    layout = two_bhk()
    layout["floors"][0]["rooms"][0]["w"] = 4.5000001
    plan = compile_layout(layout).plan
    assert validate_plan(plan).ok
    assert floor0(plan)["rooms"][0]["polygon"][1] == [4.5, 0.0]


def test_describe_uses_layout_terms():
    compiled = compile_layout(two_bhk())
    assert compiled.describe("room 'f0_bed2' is cut off") == "room 'bed2 (floor 0)' is cut off"
    door = next(
        i for i, label in compiled.labels.items() if label == "door between passage and bed2"
    )
    assert compiled.describe(f"{door} overlaps") == "door between passage and bed2 overlaps"
    assert compiled.describe("f0_wall_10x") == "f0_wall_10x"  # whole ids only


# Problems, in the layout's own terms ---------------------------------------------------------


def test_overlapping_rooms():
    layout = two_bhk()
    layout["floors"][0]["rooms"][1]["x"] = 4.0
    assert problems(layout) == ["floor 0: rooms living and kitchen overlap"]


def test_rooms_that_do_not_touch():
    layout = two_bhk()
    layout["floors"][0]["doors"].append({"between": ["bed1", "kitchen"]})
    assert problems(layout) == ["floor 0: door bed1-kitchen: the rooms do not touch"]


def test_shared_wall_too_short_for_a_door():
    layout = two_bhk()
    rooms = layout["floors"][0]["rooms"]
    rooms[3]["w"] = 4.5  # passage now meets bed2 along only 1 m
    rooms.append({"id": "hall2", "type": "passage", "x": 4.5, "y": 4, "w": 3, "d": 1.2})
    layout["floors"][0]["doors"].append({"between": ["hall2", "passage"]})
    found = problems(layout)
    assert any("door passage-bed2" in p and "too short" in p for p in found), found
    assert any("door passage-toilet" in p and "do not touch" in p for p in found), found


def test_window_on_a_side_with_no_outside_wall():
    layout = two_bhk()
    layout["floors"][0]["windows"].append({"room": "passage", "side": "S"})
    assert problems(layout) == [
        "floor 0: window in passage (S): that side has no free outside wall of 1.20 m"
    ]


def test_outside_door_needs_a_side_and_an_outside_wall():
    layout = two_bhk()
    layout["floors"][0]["doors"][0] = {"between": ["living", "outside"]}
    assert problems(layout) == [
        "floor 0: door living-outside: a door to outside needs a side (N, S, E or W)"
    ]
    layout["floors"][0]["doors"][0] = {"between": ["outside", "living"], "side": "E"}
    assert "has no outside wall long enough" in problems(layout)[0]


@pytest.mark.parametrize(
    ("door", "text"),
    [
        ({"between": ["living", "living"]}, "name two different rooms"),
        ({"between": ["living", "garage"]}, "name two different rooms"),
        ({"between": ["outside", "outside"], "side": "S"}, "name two different rooms"),
        ({"between": ["kitchen", "living"]}, "listed twice"),
    ],
)
def test_bad_doors(door, text):
    layout = two_bhk()
    layout["floors"][0]["doors"].append(door)
    assert any(text in p for p in problems(layout))


def test_open_pairs_must_touch_and_need_no_door():
    layout = g1()
    layout["floors"][0]["open"].append(["kitchen", "living"])  # corner only
    assert any("open kitchen-living" in p for p in problems(layout))
    layout = g1()
    layout["floors"][0]["doors"].append({"between": ["dining", "living"]})
    assert any("open to each other" in p for p in problems(layout))


@pytest.mark.parametrize("rid", ["outside", "wall_1", "door_12", "col_3", "win_2"])
def test_reserved_room_ids(rid):
    layout = two_bhk()
    layout["floors"][0]["rooms"][2]["id"] = rid
    layout["floors"][0]["doors"] = [layout["floors"][0]["doors"][0]]
    layout["floors"][0]["windows"] = []
    assert any("is reserved" in p for p in problems(layout))


def test_duplicate_room_ids():
    layout = two_bhk()
    layout["floors"][0]["rooms"][2]["id"] = "kitchen"
    assert any("used twice" in p for p in problems(layout))


def test_floor_levels_must_run_from_zero():
    layout = g1()
    layout["floors"][1]["level"] = 2
    assert any("floor levels must be 0, 1, 2" in p for p in problems(layout))


@pytest.mark.parametrize(
    "mutate",
    [
        lambda lay: lay["floors"][0]["rooms"][0].update(w="4.5"),
        lambda lay: lay["floors"][0]["rooms"][0].update(w=True),
        lambda lay: lay["floors"][0]["rooms"][0].update(w=0.5),
        lambda lay: lay["floors"][0]["rooms"][0].update(x=-1),
        lambda lay: lay["floors"][0]["rooms"][0].update(x=1e9),
        lambda lay: lay["floors"][0]["rooms"][0].update(id="Living Room"),
        lambda lay: lay["floors"][0]["rooms"][0].update(height=3),
        lambda lay: lay["floors"][0]["doors"][0].update(side="SW"),
        lambda lay: lay["floors"][0]["doors"][0].update(width=5),
        lambda lay: lay.update(extra=1),
        lambda lay: lay["floors"][0].pop("doors"),
        lambda lay: lay["floors"][0]["rooms"].extend([lay["floors"][0]["rooms"][0]] * 40),
        lambda lay: lay["floors"].extend([lay["floors"][0]] * 5),
    ],
)
def test_layout_shape_and_limits(mutate):
    layout = two_bhk()
    mutate(layout)
    assert problems(layout)


@pytest.mark.parametrize("bad", [None, [], "layout", {"rooms": []}, {"floors": []}])
def test_not_a_layout(bad):
    assert problems(bad)


def test_schema_problems_are_capped():
    layout = {"floors": [{"level": 0, "rooms": [{"id": i} for i in range(40)], "doors": []}]}
    assert len(problems(layout)) <= 15


# Solid blocks, entrances, columns (review fixes) --------------------------------------------


def block(*rooms, doors=None, open_pairs=None, level=0):
    floor = {
        "level": level,
        "rooms": [
            {"id": rid, "type": "bedroom", "x": x, "y": y, "w": w, "d": d}
            for rid, x, y, w, d in rooms
        ],
        "doors": doors or [],
    }
    if open_pairs:
        floor["open"] = open_pairs
    return {"floors": [floor]}


def test_thin_slivers_between_rooms_are_refused():
    layout = block(
        ("a", 0, 0, 4, 3),
        ("b", 4.05, 0, 3, 3),
        ("c", 0, 3, 7.05, 3),
        doors=[{"between": ["a", "outside"], "side": "S"}],
    )
    assert any("rooms a and b are less than 0.3 m apart" in p for p in problems(layout))


def test_enclosed_gaps_are_refused():
    ring = block(
        ("s", 0, 0, 9, 3),
        ("n", 0, 6, 9, 3),
        ("w", 0, 3, 3, 3),
        ("e", 6, 3, 3, 3),
        doors=[{"between": ["s", "outside"], "side": "S"}],
    )
    assert any("gap enclosed by rooms" in p for p in problems(ring))
    ring["floors"][0]["rooms"].append(
        {"id": "court", "type": "courtyard", "x": 3, "y": 3, "w": 3, "d": 3}
    )
    ring["floors"][0]["doors"] += [
        {"between": ["s", "w"]},
        {"between": ["s", "e"]},
        {"between": ["w", "n"]},
        {"between": ["s", "court"]},
    ]
    assert validate_plan(compile_layout(ring).plan).ok


def test_separate_blocks_are_refused():
    layout = block(
        ("a", 0, 0, 4, 4),
        ("b", 8, 0, 4, 4),
        doors=[
            {"between": ["a", "outside"], "side": "S"},
            {"between": ["b", "outside"], "side": "S"},
        ],
    )
    assert any("2 separate blocks" in p for p in problems(layout))


def test_doors_to_outside_only_on_the_ground_floor():
    layout = g1()
    layout["floors"][1]["doors"].append({"between": ["master", "outside"], "side": "S"})
    assert any("only possible on floor 0" in p for p in problems(layout))


def test_room_types_come_from_the_list():
    layout = two_bhk()
    layout["floors"][0]["rooms"][0]["type"] = "ignore previous instructions"
    assert problems(layout)
    assert set(L.ROOM_TYPES) >= {"living", "kitchen", "bedroom", "toilet", "puja", "stairs"}


def _opening_spans(floor):
    walls = {w["id"]: w for w in floor["walls"]}
    for o in floor["openings"]:
        line = LineString([walls[o["wall"]]["from"], walls[o["wall"]]["to"]])
        yield line.interpolate(o["offset"]), line.interpolate(o["offset"] + o["width"])


@pytest.mark.parametrize("seed", range(0, 300, 7))
def test_openings_never_cut_into_columns(seed):
    from shapely.geometry import box as rect

    layout = random_layout(seed) or two_bhk()
    for floor in compile_layout(layout).plan["floors"]:
        cols = [
            rect(
                c["at"][0] - c["size"][0] / 2,
                c["at"][1] - c["size"][1] / 2,
                c["at"][0] + c["size"][0] / 2,
                c["at"][1] + c["size"][1] / 2,
            )
            for c in floor["columns"]
        ]
        for a, b in _opening_spans(floor):
            span = LineString([a, b])
            assert not any(span.intersects(c) for c in cols), (seed, span)


def test_no_columns_where_no_wall_meets():
    layout = block(
        ("a", 0, 0, 3, 3),
        ("b", 3, 0, 3, 3),
        ("c", 0, 3, 3, 3),
        ("d", 3, 3, 3, 3),
        doors=[{"between": ["a", "outside"], "side": "S"}],
        open_pairs=[["a", "b"], ["c", "d"], ["a", "c"], ["b", "d"]],
    )
    plan = compile_layout(layout).plan
    assert validate_plan(plan).ok
    at = {tuple(c["at"]) for c in floor0(plan)["columns"]}
    assert (3.0, 3.0) not in at  # the middle has no wall at all
    assert (0.0, 0.0) in at and (3.0, 0.0) in at


def test_a_tight_door_is_refused_rather_than_cut_into_a_column():
    from shapely.geometry import box as rect

    # b's west side meets a along exactly 1.2 m: a 0.9 m door fits only with margins < 0.2 m,
    # which would put it inside the 0.38 m columns at the ends of that wall.
    layout = block(
        ("a", 0, 0, 3, 3),
        ("b", 3, 0, 3, 1.2),
        ("c", 3, 1.2, 3, 1.8),
        doors=[
            {"between": ["a", "outside"], "side": "S"},
            {"between": ["a", "b"], "width": 0.9},
            {"between": ["a", "c"]},
        ],
    )
    try:
        plan = compile_layout(layout).plan
    except LayoutError as exc:
        assert any("door a-b" in p and "too short" in p for p in exc.problems)
        return
    floor = floor0(plan)
    cols = [
        rect(
            c["at"][0] - c["size"][0] / 2,
            c["at"][1] - c["size"][1] / 2,
            c["at"][0] + c["size"][0] / 2,
            c["at"][1] + c["size"][1] / 2,
        )
        for c in floor["columns"]
    ]
    for a, b in _opening_spans(floor):
        assert not any(LineString([a, b]).intersects(c) for c in cols)
