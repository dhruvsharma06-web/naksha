"""Second readings: a stop_work held back from one photo is confirmed by another photo.

``check_photo`` never lets one reading stop work: a stop_work from a photo is reported as
fix_this_week with ``needs_confirmation`` (PROVISIONAL policy, docs/decisions.md). This module
confirms it when an earlier reading of the same element and quantity agrees:

- it is from the same project, and from a different photo: another photo id *and* other file
  bytes, so the same file uploaded twice is not a second reading;
- it was read at least ``MIN_GAP`` and at most ``CONFIRM_WINDOW`` before now (two uploads a
  minute apart are one look at the site; an old reading says nothing about today's wall);
- judged again now, against the current plan and with the same photo rules, it is a held
  stop_work on its own (the stored verdict is never trusted, and a plan change since then
  counts);
- the two values agree within their combined uncertainty, and never more than
  ``MAX_AGREEMENT_CM`` apart.

Then the severity becomes stop_work and ``confirmed_by`` names the other photo.

What this does NOT stop: someone who can upload twice can confirm a planted or staged scene
(a re-encoded copy has new bytes; the same note can be in two photos), and the same
hallucination can repeat. It filters single bad readings, nothing more. So a confirmed
stop_work is a recommendation to the owner, shown with both photos and both readings, and
never acted on or sent to anyone without the owner's approval (agents/common/approvals.py).

Nothing here calls a model or stores anything. The caller (S3.3) passes the stored readings,
ideally already scoped to the project, element and window; they are filtered here anyway, and
for each held reading at most ``MAX_CANDIDATES`` are judged again, closest value first. If
that search finds no corroboration, the reading stays held. Malformed stored rows are skipped.
"""

from __future__ import annotations

import copy
import math
import re
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta

from agents.site_watch.compare import BadObservation, Comparison
from agents.site_watch.watch import MIN_UNCERTAINTY_CM, Measurement, SiteCheck, assess_reading

# PROVISIONAL (docs/decisions.md)
CONFIRM_WINDOW = timedelta(days=7)
MIN_GAP = timedelta(hours=1)
MAX_AGREEMENT_CM = 5.0
MAX_CANDIDATES = 50
SHA256 = re.compile(r"^[0-9a-f]{64}$")


@dataclass(frozen=True)
class Reading:
    """One stored measurement from an earlier photo check."""

    project_id: str
    photo_id: str
    photo_sha256: str
    element_id: str
    quantity: str
    value_m: float
    uncertainty_cm: float
    read_at: datetime  # timezone-aware


def readings(project_id: str, check: SiteCheck, read_at: datetime) -> list[Reading]:
    """What to store from a check, so later photos can confirm against it."""
    _aware(read_at)
    return [
        Reading(
            project_id,
            check.photo_id,
            check.photo_sha256,
            m.element_id,
            m.quantity,
            m.value_m,
            m.uncertainty_cm,
            read_at,
        )
        for m in check.measurements
    ]


def confirm(
    plan: dict, project_id: str, check: SiteCheck, history: Iterable[Reading], now: datetime
) -> SiteCheck:
    """``check`` (of a photo in ``project_id``) with every held stop_work that an earlier photo
    agrees with raised to stop_work. The input check is not changed."""
    _aware(now)
    if not isinstance(project_id, str) or not project_id:
        raise ValueError("project_id is required")
    sha = _sha(check.photo_sha256)
    if sha is None:
        return check  # without the file's hash a re-upload cannot be told apart: confirm nothing
    held = {(m.element_id, m.quantity) for c, m in check.pairs if _is_held(c)}
    if not held:
        return check
    candidates: dict[tuple[str, str], list[Reading]] = {key: [] for key in held}
    for r in history:
        if _usable(r, project_id, check.photo_id, sha, now) and (key := _key(r)) in held:
            candidates[key].append(r)
    comparisons = []
    for comparison, m in check.pairs:
        other = None
        if _is_held(comparison):
            near = sorted(candidates[(m.element_id, m.quantity)], key=lambda r: _gap(r, m))
            other = next((r for r in near[:MAX_CANDIDATES] if _agrees(plan, r, m)), None)
        comparisons.append(_confirmed(comparison, other) if other else comparison)
    return replace(check, comparisons=comparisons)


def _is_held(c: Comparison) -> bool:
    return c.needs_confirmation and c.could_be == "stop_work" and c.deviation is not None


def _aware(when: datetime) -> None:
    if not isinstance(when, datetime) or when.utcoffset() is None:
        raise ValueError("times must be timezone-aware datetimes")


def _sha(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    value = value.lower()
    return value if SHA256.fullmatch(value) else None


def _key(r: Reading) -> tuple[object, object]:
    return (r.element_id, r.quantity)


def _number(value: object) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:  # an int too large for a float
        return False


def _usable(r: object, project_id: str, photo_id: str, sha: str, now: datetime) -> bool:
    """Cheap checks on a stored row, before any re-judging."""
    if not isinstance(r, Reading) or r.project_id != project_id:
        return False
    if not isinstance(r.read_at, datetime) or r.read_at.utcoffset() is None:
        return False
    if not now - CONFIRM_WINDOW <= r.read_at <= now - MIN_GAP:
        return False
    if not isinstance(r.photo_id, str) or not r.photo_id or r.photo_id == photo_id:
        return False
    other_sha = _sha(r.photo_sha256)
    if other_sha is None or other_sha == sha:
        return False
    if not isinstance(r.element_id, str) or not isinstance(r.quantity, str):
        return False
    return _number(r.value_m) and _number(r.uncertainty_cm)


def _gap(r: Reading, m: Measurement) -> float:
    return abs(float(r.value_m) - m.value_m)


def _agrees(plan: dict, r: Reading, m: Measurement) -> bool:
    try:
        u = max(float(r.uncertainty_cm), MIN_UNCERTAINTY_CM)  # as check_photo
        again = assess_reading(plan, r.photo_id, r.element_id, r.quantity, r.value_m, u)
        if not (again.needs_confirmation and again.could_be == "stop_work"):
            return False
        apart_cm = round(_gap(r, m) * 100, 6)
    except (BadObservation, ArithmeticError, TypeError, ValueError):
        return False  # one malformed stored row must not end the check
    return apart_cm <= min(u + m.uncertainty_cm, MAX_AGREEMENT_CM)


def _confirmed(comparison: Comparison, other: Reading) -> Comparison:
    deviation = copy.deepcopy(comparison.deviation)
    deviation["severity"] = "stop_work"
    return replace(
        comparison,
        deviation=deviation,
        could_be=None,
        needs_confirmation=False,
        confirmed_by=other.photo_id,
    )
