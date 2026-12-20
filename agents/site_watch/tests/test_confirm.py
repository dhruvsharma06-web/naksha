"""Second readings: a held stop_work is confirmed only by an agreeing reading from another photo."""

from __future__ import annotations

import copy
import hashlib
from datetime import UTC, datetime, timedelta

import pytest

from agents.site_watch import confirm as confirm_module
from agents.site_watch.confirm import CONFIRM_WINDOW, MIN_GAP, Reading, readings
from agents.site_watch.confirm import confirm as confirm_in
from agents.site_watch.tests.test_watch import PHOTO, PLAN, measure, real_photo, run
from contracts.validation import response_validator

NOW = datetime(2026, 12, 13, 10, 0, tzinfo=UTC)
PRJ = "prj_" + "1" * 32
OTHER_PHOTO = real_photo(801, 600)
OTHER_SHA = hashlib.sha256(OTHER_PHOTO).hexdigest()


def confirm(plan, check, history, now, project_id=PRJ):
    return confirm_in(plan, project_id, check, history, now)


def held():
    # Wall f0_w_s is 0.23 m; read as 0.15 (8 cm off, stop_work by policy) and held.
    check, _ = run(measure("f0_w_s", "thickness_m", 0.15))
    (c,) = check.comparisons
    assert (c.deviation["severity"], c.needs_confirmation) == ("fix_this_week", True)
    return check


def earlier(value=0.16, **kw):
    fields = {
        "project_id": PRJ,
        "photo_id": "pho_0",
        "photo_sha256": OTHER_SHA,
        "element_id": "f0_w_s",
        "quantity": "thickness_m",
        "value_m": value,
        "uncertainty_cm": 1.0,
        "read_at": NOW - timedelta(days=2),
        **kw,
    }
    return Reading(**fields)


def severity(check):
    (c,) = check.comparisons
    return c.deviation["severity"] if c.deviation else c.verdict


def test_an_agreeing_reading_from_another_photo_confirms_stop_work():
    check = held()
    out = confirm(PLAN, check, [earlier()], NOW)
    (c,) = out.comparisons
    assert c.deviation["severity"] == "stop_work"
    assert (c.needs_confirmation, c.could_be, c.confirmed_by) == (False, None, "pho_0")
    response_validator("/projects/{id}/deviations", "get", 200).validate(out.deviations)


def test_the_input_check_is_not_changed():
    check = held()
    before = copy.deepcopy(check.comparisons)
    confirm(PLAN, check, [earlier()], NOW)
    assert check.comparisons == before


@pytest.mark.parametrize(
    "reading",
    [
        earlier(0.19),  # 4 cm off: fix_this_week on its own, not stop_work
        earlier(0.12),  # stop_work too, but 3 cm from 0.15 with +-1 cm each: they disagree
        earlier(photo_id="pho_1"),  # the same photo id as the check
        earlier(photo_id=""),
        earlier(photo_sha256=hashlib.sha256(PHOTO).hexdigest()),  # the same file re-uploaded
        earlier(read_at=NOW - CONFIRM_WINDOW - timedelta(seconds=1)),  # too old
        earlier(read_at=NOW + timedelta(minutes=1)),  # from the future
        earlier(read_at=NOW - MIN_GAP + timedelta(seconds=1)),  # moments before: one look
        earlier(project_id="prj_" + "9" * 32),  # another project with the same element ids
        earlier(photo_sha256="x" * 64),  # not a hash
        earlier(photo_sha256=OTHER_SHA + "\n"),
        earlier(photo_sha256=hashlib.sha256(PHOTO).hexdigest().upper()),  # same file, uppercase
        earlier(value_m=10**400),  # too big for a float
        earlier(read_at=datetime(2026, 12, 12, 10, 0)),  # no time zone
        earlier(element_id="f0_w_n"),  # another wall
        earlier(uncertainty_cm=4.0),  # 8 - 4 = 4 cm: not stop_work on its own
        earlier(value_m=float("nan")),
        earlier(value_m=float("inf")),
        earlier(uncertainty_cm=float("nan")),
        earlier(uncertainty_cm=float("inf")),
        earlier(value_m=True),
        earlier(value_m="0.16"),
        earlier(uncertainty_cm=None),
        earlier(element_id=["f0_w_s"]),
        earlier(photo_id=None),
        "not a reading",
    ],
)
def test_a_reading_that_should_not_count_confirms_nothing(reading):
    out = confirm(PLAN, held(), [reading], NOW)
    assert severity(out) == "fix_this_week"
    assert out.comparisons[0].needs_confirmation


def test_agreement_at_exactly_the_combined_uncertainty_counts():
    assert severity(confirm(PLAN, held(), [earlier(0.17)], NOW)) == "stop_work"  # 2 cm apart


def test_the_earlier_reading_is_judged_against_the_current_plan():
    plan = copy.deepcopy(PLAN)
    wall = next(w for w in plan["floors"][0]["walls"] if w["id"] == "f0_w_s")
    wall["thickness"] = 0.2  # 0.16 is now only 4 cm off: fix_this_week, no confirmation
    assert severity(confirm(plan, held(), [earlier()], NOW)) == "fix_this_week"


def test_a_stored_uncertainty_below_one_centimetre_gets_the_floor():
    # 0.13 at +-0 would disagree with 0.15 +-1 (2 > 1); with the 1 cm floor it agrees (2 <= 2).
    assert severity(confirm(PLAN, held(), [earlier(0.13, uncertainty_cm=0.0)], NOW)) == (
        "stop_work"
    )


def test_only_held_readings_are_raised():
    check, _ = run(measure("f0_d_bed1", "width_m", 0.78))  # fix_this_week, not held
    reading = earlier(element_id="f0_d_bed1", quantity="width_m", value_m=0.78)
    out = confirm(PLAN, check, [reading], NOW)
    assert out.comparisons == check.comparisons


def test_a_reading_not_held_itself_is_never_raised_by_an_earlier_stop_work():
    # 0.185 is 4.5 +- 1 cm off: fix_this_week that could be stop_work, but not held. The earlier
    # 0.17 is a held stop_work and agrees, yet this photo alone does not say stop_work.
    check, _ = run(measure("f0_w_s", "thickness_m", 0.185))
    c = check.comparisons[0]
    assert (c.deviation["severity"], c.could_be, c.needs_confirmation) == (
        "fix_this_week",
        "stop_work",
        False,
    )
    out = confirm(PLAN, check, [earlier(0.17)], NOW)
    assert severity(out) == "fix_this_week"


def test_without_the_files_hash_nothing_is_confirmed():
    check = held()
    check.photo_sha256 = ""
    assert confirm(PLAN, check, [earlier()], NOW) is check


def test_a_flood_of_other_readings_cannot_hide_one_that_agrees(monkeypatch):
    monkeypatch.setattr(confirm_module, "MAX_CANDIDATES", 3)
    junk = [earlier(0.12, photo_id=f"pho_j{i}") for i in range(100)]  # held but 3 cm away
    others = [earlier(0.8, element_id="f0_d_bed1", quantity="width_m")] * 100
    assert severity(confirm(PLAN, held(), [*junk, *others, earlier()], NOW)) == "stop_work"


def test_only_max_candidates_are_judged_again(monkeypatch):
    monkeypatch.setattr(confirm_module, "MAX_CANDIDATES", 1)
    closest = earlier(0.15, uncertainty_cm=4.0)  # nearest value, but not stop_work on its own
    assert severity(confirm(PLAN, held(), [earlier(), closest], NOW)) == "fix_this_week"


@pytest.mark.parametrize(("value", "u", "confirmed"), [(0.66, 3.0, True), (0.63, 8.0, False)])
def test_agreement_never_stretches_past_five_centimetres(value, u, confirmed):
    # Door 0.9 read as 0.70 (held). 0.63 +- 8 is held too and "agrees" within 9 cm, but the
    # two are 7 cm apart: a wide claimed uncertainty must not make any two readings agree.
    check, _ = run(measure("f0_d_bed1", "width_m", 0.70))
    reading = earlier(value, uncertainty_cm=u, element_id="f0_d_bed1", quantity="width_m")
    out = confirm(PLAN, check, [reading], NOW)
    assert (severity(out) == "stop_work") is confirmed


def test_the_project_is_required():
    with pytest.raises(ValueError, match="project_id"):
        confirm(PLAN, held(), [earlier()], NOW, project_id="")


def test_now_must_have_a_time_zone():
    with pytest.raises(ValueError, match="timezone"):
        confirm(PLAN, held(), [earlier()], datetime(2026, 12, 13, 10, 0))


def test_stored_readings_from_one_check_confirm_the_next():
    first, _ = run(measure("f0_w_s", "thickness_m", 0.16), data=OTHER_PHOTO)
    first.photo_id = "pho_0"
    stored = readings(PRJ, first, NOW - timedelta(hours=3))
    assert stored[0].photo_sha256 == OTHER_SHA
    assert severity(confirm(PLAN, held(), stored, NOW)) == "stop_work"


def test_a_check_records_the_uploaded_files_hash():
    assert held().photo_sha256 == hashlib.sha256(PHOTO).hexdigest()
