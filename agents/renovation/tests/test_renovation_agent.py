"""Renovation agent tests. No AWS calls: models and clients are fakes."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from agents.common.plan_validator import validate_plan
from agents.renovation import agent as renovation_agent
from agents.renovation import photos, pricing, sample, sketch

SKETCH = sample.SKETCH


def room(name, rtype, w, d, row=0):
    return {"name": name, "type": rtype, "width_m": w, "depth_m": d, "row": row}


# --- sketch ---------------------------------------------------------------------------------


def test_sketch_gives_a_valid_plan_with_doors_and_windows():
    out = sketch.draft_plan(SKETCH)
    assert out["valid"], out["validation"]
    assert validate_plan(out["plan"]).ok
    floor = out["plan"]["floors"][0]
    ids = {r["id"] for r in floor["rooms"]}
    assert ids == {"f0_living_room", "f0_kitchen", "f0_bedroom", "f0_toilet", "f0_passage"}
    living = next(r for r in floor["rooms"] if r["id"] == "f0_living_room")
    assert living["polygon"] == [[0, 0], [4.5, 0], [4.5, 3.6], [0, 3.6]]
    kinds = [o["id"] for o in floor["openings"]]
    assert "f0_d_entrance" in kinds
    assert sum(o["type"] == "door" for o in floor["openings"]) == 5  # 4 rooms + entrance
    assert "f0_win_passage" not in kinds  # passages get no window
    assert out["room_names"]["f0_living_room"] == "Living room"


def test_walls_are_thick_outside_and_thin_between_rooms_and_never_doubled():
    floor = sketch.draft_plan(SKETCH)["plan"]["floors"][0]
    thick = {w["thickness"] for w in floor["walls"]}
    assert thick == {0.23, 0.115}
    spans = [(tuple(w["from"]), tuple(w["to"])) for w in floor["walls"]]
    assert len(spans) == len(set(spans))
    shared = [w for w in floor["walls"] if w["from"] == [4.5, 0] and w["to"] == [4.5, 3.6]]
    assert shared and shared[0]["thickness"] == 0.115


def test_toilet_gets_a_narrow_door_and_a_high_ventilator():
    floor = sketch.draft_plan(SKETCH)["plan"]["floors"][0]
    ops = {o["id"]: o for o in floor["openings"]}
    assert ops["f0_d_toilet"]["width"] == 0.75
    assert ops["f0_win_toilet"]["width"] == 0.6 and ops["f0_win_toilet"]["sill"] == 1.5


def test_uneven_rows_leave_space_in_no_room_and_say_so():
    rooms = [
        room("Hall", "living", 3, 3),
        room("Bed", "bedroom", 3, 3),
        room("Back one", "bedroom", 2, 3, 1),
        room("Back two", "bedroom", 2, 2, 1),  # shorter, in the middle: a closed gap behind it
        room("Back three", "store", 2, 3, 1),
        room("Rear", "kitchen", 6, 2, 2),
    ]
    out = sketch.draft_plan({"rooms": rooms})
    assert any("in no room" in w for w in out["warnings"])


def test_unreachable_room_is_reported_not_hidden():
    # "Nook" touches only "Back" along 1.0 m: too short for a door with clearance
    rooms = [
        room("Hall", "living", 3, 3),
        room("Back", "bedroom", 3, 3, 1),
        room("Nook", "store", 1.5, 1.0, 1),
    ]
    out = sketch.draft_plan({"rooms": rooms})
    assert any("no wall long enough" in w for w in out["warnings"])
    assert not out["valid"]
    assert "room_unreachable" in {e["code"] for e in out["validation"]["errors"]}


@pytest.mark.parametrize(
    "bad, words",
    [
        (None, "rooms must be a list"),
        ({"rooms": []}, "1 to 30"),
        ({"rooms": [room("A", "living", 0.5, 3)]}, "width_m"),
        ({"rooms": [room("A", "living", 3, 30)]}, "depth_m"),
        ({"rooms": [room("A", "living", True, 3)]}, "width_m"),
        ({"rooms": [room("A", "living", 3, 3), room("a", "bedroom", 3, 3)]}, "used twice"),
        ({"rooms": [room("A", "Living Room!", 3, 3)]}, "type"),
        ({"rooms": [room("A", "living", 3, 3, 1)]}, "row 0"),
        ({"rooms": [room("A", "living", 3, 3, 11)]}, "row must"),
        ({"rooms": [room("A", "living", 3, 3)], "entrance": "B"}, "entrance"),
        (
            {"rooms": [room("A", "living", 3, 3), room("B", "bedroom", 3, 3, 1)], "entrance": "B"},
            "row 0",
        ),
    ],
)
def test_bad_sketches_are_refused(bad, words):
    with pytest.raises(sketch.BadSketch, match=words):
        sketch.draft_plan(bad)


# --- pricing --------------------------------------------------------------------------------


PLAN = sketch.draft_plan(SKETCH)["plan"]


def test_retiling_uses_floor_area_and_wet_tiles_in_toilets():
    out = pricing.price_changes(
        PLAN,
        [
            {"room": "f0_kitchen", "kind": "retile_floor"},
            {"room": "f0_toilet", "kind": "retile_floor"},
        ],
    )
    kitchen, toilet = out["lines"]
    assert kitchen["item"] == "Flooring, other rooms" and kitchen["quantity"] == 9.72
    assert toilet["item"] == "Flooring, toilets and wet areas" and toilet["quantity"] == 4.95
    assert kitchen["low_inr"] < kitchen["median_inr"] < kitchen["high_inr"]
    assert "MCGM" in kitchen["rate"]["source"]
    assert out["totals"]["median_inr"] == kitchen["median_inr"] + toilet["median_inr"]


def test_wall_work_uses_perimeter_times_wall_height():
    from agents.cost.boq import wall_height

    out = pricing.price_changes(PLAN, [{"room": "f0_living_room", "kind": "repaint_walls"}])
    assert out["lines"][0]["quantity"] == round(2 * (4.5 + 3.6) * wall_height(), 2)
    assert any("upper bound" in n for n in out["notes"])


def test_partition_is_masonry_plus_both_faces():
    out = pricing.price_changes(
        PLAN, [{"room": "f0_bedroom", "kind": "new_partition", "length_m": 2}]
    )
    items = [line["item"] for line in out["lines"]]
    assert items == [
        "Brick masonry, 115 mm walls",
        "Internal plaster on walls",
        "Interior paint, walls",
    ]
    assert out["lines"][1]["quantity"] == 2 * out["lines"][0]["quantity"]


def test_changes_without_a_cited_rate_are_listed_not_guessed():
    out = pricing.price_changes(PLAN, [{"room": "f0_kitchen", "kind": "new_window"}])
    assert out["lines"] == [] and out["totals"]["median_inr"] == 0
    assert "no cited rate" in out["not_priced"][0]["reason"]


@pytest.mark.parametrize(
    "bad",
    [
        [],
        "retile",
        [{"room": "f0_kitchen", "kind": "gold_plating"}],
        [{"room": "f0_nowhere", "kind": "retile_floor"}],
        [{"room": "f0_bedroom", "kind": "new_partition"}],
        [{"room": "f0_bedroom", "kind": "new_partition", "length_m": 50}],
    ],
)
def test_bad_change_lists_are_refused(bad):
    with pytest.raises(pricing.BadChanges):
        pricing.price_changes(PLAN, bad)


# --- photos ---------------------------------------------------------------------------------


class FakeBody:
    def __init__(self, data: bytes) -> None:
        self.data = data

    def read(self, n: int) -> bytes:
        return self.data[:n]


class FakeS3:
    def __init__(self, data: bytes = b"jpeg bytes", size: int | None = None) -> None:
        self.data = data
        self.size = len(data) if size is None else size
        self.calls: list = []

    def head_object(self, **kw):
        self.calls.append(("head", kw))
        return {"ContentLength": self.size}

    def get_object(self, **kw):
        self.calls.append(("get", kw))
        return {"Body": FakeBody(self.data)}


class FakeBedrock:
    def __init__(self, text: str | None = None, fail: bool = False) -> None:
        self.text = text or json.dumps(
            {
                "notes": [
                    {
                        "element": "floor tiles",
                        "condition": "worn",
                        "note": "Cracked tiles near the door.",
                    }
                ]
            }
        )
        self.fail = fail
        self.calls: list = []

    def converse(self, **kw):
        self.calls.append(kw)
        if self.fail:
            raise RuntimeError("throttled")
        return {
            "output": {"message": {"content": [{"text": self.text}]}},
            "usage": {"inputTokens": 900, "outputTokens": 40},
        }


def test_photo_reader_sends_the_image_and_labels_the_notes(monkeypatch):
    monkeypatch.setenv("RENOVATION_MODEL_ID", "test-model")
    s3, bedrock = FakeS3(), FakeBedrock()
    read = photos.make_photo_reader(s3, bedrock)
    out = read({"room": "f0_kitchen", "bucket": "b", "key": "p1/uploads/u1.jpg"}, "kitchen")
    image = bedrock.calls[0]["messages"][0]["content"][0]["image"]
    assert image == {"format": "jpeg", "source": {"bytes": b"jpeg bytes"}}
    assert bedrock.calls[0]["modelId"] == "test-model"
    assert out["notes"] == [
        {
            "element": "floor tiles",
            "condition": "worn",
            "note": "Cracked tiles near the door.",
            "source": "model_reading",
        }
    ]
    assert out["model_id"] == "test-model" and out["usage"]["input_tokens"] == 900


def test_photo_reader_needs_a_model_id(monkeypatch):
    monkeypatch.delenv("RENOVATION_MODEL_ID", raising=False)
    with pytest.raises(photos.PhotoError) as exc:
        photos.make_photo_reader(FakeS3(), FakeBedrock())
    assert exc.value.code == "model_not_configured"


def test_large_photo_is_refused_before_download():
    s3 = FakeS3(size=photos.MAX_IMAGE_BYTES + 1)
    with pytest.raises(photos.PhotoError) as exc:
        photos.read_image("b", "k.jpg", s3)
    assert exc.value.code == "too_large"
    assert [c[0] for c in s3.calls] == ["head"]


@pytest.mark.parametrize(
    "reply, notes",
    [
        (
            'Here: {"notes": [{"element": "wall", "condition": "rusty", "note": "Damp."}]}',
            1,
        ),
        ('{"notes": [{"element": "wall", "note": ""}, "x"]}', 0),
    ],
)
def test_model_replies_are_checked(reply, notes):
    out = photos.parse_notes(reply)
    assert len(out) == notes
    if out:
        assert out[0]["condition"] == "unclear"  # unknown condition is not passed on


@pytest.mark.parametrize("reply", ["no json here", '{"notes": "none"}', "{bad json}"])
def test_model_reply_in_the_wrong_shape_is_an_error(reply):
    with pytest.raises(photos.PhotoError) as exc:
        photos.parse_notes(reply)
    assert exc.value.code == "model_bad_reply"


def test_model_failure_is_retryable():
    with pytest.raises(photos.PhotoError) as exc:
        photos.describe_photo(b"x", "jpeg", "kitchen", "m", FakeBedrock(fail=True))
    assert exc.value.code == "model_unavailable" and exc.value.retryable


@pytest.mark.parametrize(
    "bad",
    [
        [],
        [{"room": "f0_nowhere", "bucket": "b", "key": "a.jpg"}],
        [{"room": "f0_kitchen", "bucket": "b", "key": "a.gif"}],
        [{"room": "f0_kitchen", "bucket": "b", "key": "../a.jpg"}],
        [{"room": "f0_kitchen", "key": "a.jpg"}],
    ],
)
def test_bad_photo_lists_are_refused(bad):
    with pytest.raises(photos.PhotoError):
        photos.parse_photos(bad, {"f0_kitchen"})


# --- agent ----------------------------------------------------------------------------------


class FakeResult:
    def __init__(self, text: str) -> None:
        self.text = text
        self.metrics = SimpleNamespace(
            accumulated_usage={"inputTokens": 100, "outputTokens": 30, "totalTokens": 130}
        )

    def __str__(self) -> str:
        return self.text


def fake_factory(seen: dict):
    def factory(tools):
        seen["tools"] = tools

        def agent(question):
            seen["tool_output"] = tools[0]()
            return FakeResult("Retiling costs about Rs 24,000.")

        return agent

    return factory


def must_not_build(_tools):
    raise AssertionError("no question: the model must not be built")


def test_sketch_and_changes_without_a_question_use_no_model():
    out = renovation_agent.handle({"sketch": SKETCH, "changes": sample.CHANGES}, must_not_build)
    assert out["valid"] and out["pricing"]["totals"]["median_inr"] > 0
    assert "photo_notes" not in out and "answer" not in out


def test_question_reads_the_result_through_the_tool():
    seen: dict = {}
    out = renovation_agent.handle(
        {"sketch": SKETCH, "changes": sample.CHANGES, "question": "What will it cost?"},
        fake_factory(seen),
    )
    assert out["answer"] == "Retiling costs about Rs 24,000."
    assert seen["tool_output"]["pricing"]["totals"] == out["pricing"]["totals"]
    assert out["usage"]["total_tokens"] == 130


def test_model_errors_keep_the_code_result():
    def broken(_tools):
        raise RuntimeError("no model id")

    out = renovation_agent.handle({"sketch": SKETCH, "question": "Is it ok?"}, broken)
    assert out["answer_error"]["code"] == "model_not_configured" and out["valid"]

    def failing(_tools):
        def agent(_q):
            raise TimeoutError

        return agent

    out = renovation_agent.handle({"sketch": SKETCH, "question": "Is it ok?"}, failing)
    assert out["answer_error"] == {
        "code": "model_unavailable",
        "message": "the renovation model could not answer (TimeoutError)",
        "retryable": True,
    }


def test_photos_are_read_with_the_injected_reader():
    seen = []

    def reader(photo, room_type):
        seen.append((photo["key"], room_type))
        return {
            "notes": [
                {
                    "element": "wall",
                    "condition": "worn",
                    "note": "Peeling paint.",
                    "source": "model_reading",
                }
            ]
        }

    out = renovation_agent.handle(
        {"sketch": SKETCH, "photos": [{"room": "f0_kitchen", "bucket": "b", "key": "k.jpg"}]},
        must_not_build,
        reader,
    )
    assert seen == [("k.jpg", "kitchen")]
    assert out["photo_notes"][0]["room"] == "f0_kitchen"
    assert any("not an inspection" in n for n in out["notes"])


def test_photos_without_a_reader_say_so():
    out = renovation_agent.handle(
        {"sketch": SKETCH, "photos": [{"room": "f0_kitchen", "bucket": "b", "key": "k.jpg"}]},
        must_not_build,
    )
    assert out["photo_error"]["code"] == "not_configured" and out["valid"]


def test_a_given_plan_is_validated_and_priced():
    out = renovation_agent.handle(
        {"plan": PLAN, "changes": [{"room": "f0_kitchen", "kind": "repaint_ceiling"}]},
        must_not_build,
    )
    assert out["valid"] and out["pricing"]["lines"][0]["quantity"] == 9.72
    bad = json.loads(json.dumps(PLAN))
    bad["floors"][0]["openings"] = []
    out = renovation_agent.handle({"plan": bad}, must_not_build)
    assert out["error"]["code"] == "plan_invalid"


@pytest.mark.parametrize(
    "payload, code",
    [
        (None, "bad_request"),
        ({}, "bad_request"),
        ({"sketch": SKETCH, "plan": PLAN}, "bad_request"),
        ({"sketch": {"rooms": []}}, "bad_request"),
        ({"sketch": SKETCH, "question": ""}, "bad_request"),
        ({"sketch": SKETCH, "changes": [{"room": "x", "kind": "retile_floor"}]}, "bad_request"),
    ],
)
def test_bad_payloads_are_refused(payload, code):
    assert renovation_agent.handle(payload, must_not_build)["error"]["code"] == code


def test_entrypoint_builds_the_photo_reader_only_for_photos(monkeypatch):
    calls = []
    monkeypatch.setattr(renovation_agent, "photo_reader_factory", lambda: calls.append(1) or None)
    renovation_agent.invoke({"sketch": SKETCH})
    assert calls == []
    out = renovation_agent.invoke(
        {"sketch": SKETCH, "photos": [{"room": "f0_kitchen", "bucket": "b", "key": "k.jpg"}]}
    )
    assert calls == [1] and out["photo_error"]["code"] == "not_configured"


def test_sample_fixture_matches_the_code():
    assert sample.TARGET.read_text(encoding="utf-8") == sample.render(sample.build_sample())
    data = json.loads(sample.TARGET.read_text(encoding="utf-8"))
    assert data["_note"].startswith("SAMPLE DATA")
