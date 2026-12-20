"""Site Watch compare: one measured element against the approved plan -> a deviation or not.

The vision step (later) turns a site photo into measurements of plan elements, each with the
uncertainty of how it was measured (e.g. a tape visible in the photo: about 1 cm). This module
does the rest, without any model:

- ``expected`` comes from the plan, for exactly the quantities that were measured;
- ``offset_cm`` is the largest difference (a point's distance for positions);
- the severity uses the difference *minus* the uncertainty, so a poor photo never raises an
  alarm it cannot support (PRD gate: under 1 false alarm per 10 photos);
- when the measurement cannot tell whether the element is off (the difference plus the
  uncertainty reaches the smallest threshold, minus it does not), the verdict is
  ``inconclusive``: ask for a closer photo, never report "fine".

What the severities mean is Naksha's own triage policy (``SEVERITY_POLICY``), PROVISIONAL until
Dhruv confirms it (docs/decisions.md). It ranks how urgently the owner should act on a
difference from *their approved plan*; it is not a building-code tolerance and must never be
shown as one.

Quantities, in metres, in the plan's own terms:
- door / window: ``offset_m`` (from the wall's ``from`` end to the near edge), ``width_m``,
  ``sill_m``, ``head_m``
- column: ``at_m`` [x, y]
- wall: ``from_m`` [x, y], ``to_m`` [x, y], ``thickness_m``. A photo cannot tell which end
  the plan calls ``from``: measured ends are paired with the plan's ends whichever way is
  closer (one end alone: the nearer plan end), so a swapped pair is never a false alarm.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any, Literal

Severity = Literal["note", "fix_this_week", "stop_work"]
Verdict = Literal["deviation", "inconclusive", "within_policy"]

# Highest first, so the first threshold reached is the severity.
SEVERITIES: tuple[Severity, ...] = ("stop_work", "fix_this_week", "note")
RANK = {s: i for i, s in enumerate(reversed(SEVERITIES))}  # note 0 < fix_this_week 1 < stop 2


@dataclass(frozen=True)
class Thresholds:
    """Smallest difference (cm, after subtracting the uncertainty) for each severity."""

    note: float
    fix_this_week: float
    stop_work: float

    def severity(self, cm: float) -> Severity | None:
        for name in SEVERITIES:
            if cm >= getattr(self, name):
                return name
        return None


# PROVISIONAL triage policy (docs/decisions.md, 2026-12-13); not a code tolerance.
# Structure (columns, walls) is costly to put right once built on, so it escalates sooner.
STRUCTURE = Thresholds(note=1.0, fix_this_week=2.5, stop_work=5.0)
OPENING = Thresholds(note=1.0, fix_this_week=5.0, stop_work=15.0)
SEVERITY_POLICY: dict[str, Thresholds] = {
    "column": STRUCTURE,
    "wall": STRUCTURE,
    "opening": OPENING,
}

QUANTITIES: dict[str, dict[str, str]] = {
    # quantity -> "scalar" or "point"
    "opening": {"offset_m": "scalar", "width_m": "scalar", "sill_m": "scalar", "head_m": "scalar"},
    "column": {"at_m": "point"},
    "wall": {"from_m": "point", "to_m": "point", "thickness_m": "scalar"},
}

MAX_UNCERTAINTY_CM = 50.0
MAX_METRES = 1000.0  # matches no plan; guards against nonsense measurements
FAR_END_MARGIN_CM = 1e-6
PHOTO_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


class BadObservation(ValueError):
    """The measurement does not fit the plan (unknown element, wrong quantity, bad number)."""


@dataclass
class Comparison:
    verdict: Verdict
    element_id: str
    kind: str
    offset_cm: float
    # Contract shape (Deviation in contracts/openapi.yaml), only when verdict == "deviation".
    deviation: dict[str, Any] | None = None
    # The severity the difference could reach at the far end of the uncertainty: when it is
    # higher than the reported one, a closer photo could escalate it.
    could_be: Severity | None = None
    differences_cm: dict[str, float] = field(default_factory=dict)
    # Set by callers that hold back a severity until a second reading confirms it.
    needs_confirmation: bool = False
    # The other photo whose reading confirmed a held severity (agents/site_watch/confirm.py).
    confirmed_by: str | None = None


def plan_elements(plan: dict) -> dict[str, tuple[str, dict]]:
    """Every element id in a (validated) plan -> (kind, element)."""
    out: dict[str, tuple[str, dict]] = {}
    for floor in plan["floors"]:
        for kind, key in (("wall", "walls"), ("opening", "openings"), ("column", "columns")):
            for el in floor.get(key, []):
                out[el["id"]] = (kind, el)
    return out


def expected_value(kind: str, element: dict, quantity: str) -> float | list[float]:
    if kind == "opening":
        return float(element[quantity.removesuffix("_m")])
    if kind == "column":
        return [float(v) for v in element["at"]]
    if quantity == "thickness_m":
        return float(element["thickness"])
    return [float(v) for v in element[quantity.removesuffix("_m")]]


def _number(value: Any, what: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise BadObservation(f"{what} must be a number")
    v = float(value)
    if not math.isfinite(v) or abs(v) > MAX_METRES:
        raise BadObservation(f"{what} is out of range")
    return v


def _observed(shape: str, value: Any, what: str) -> float | list[float]:
    if shape == "scalar":
        v = _number(value, what)
        if v < 0:
            raise BadObservation(f"{what} cannot be negative")
        return v
    if not isinstance(value, list) or len(value) != 2:
        raise BadObservation(f"{what} must be [x, y]")
    return [_number(value[0], what), _number(value[1], what)]


def _difference_cm(expected: float | list[float], observed: float | list[float]) -> float:
    if isinstance(expected, list) and isinstance(observed, list):
        return math.dist(expected, observed) * 100.0
    if isinstance(expected, list) or isinstance(observed, list):
        raise BadObservation("a point was compared with a number")
    return abs(expected - observed) * 100.0


def _pair_wall_ends(wall: dict, observed: dict[str, Any], expected: dict[str, Any]) -> None:
    """Pair measured wall ends with the plan's ends the closer way (in place on ``expected``)."""
    ends = [[float(v) for v in wall["from"]], [float(v) for v in wall["to"]]]
    got = [observed.get("from_m"), observed.get("to_m")]
    if got[0] is not None and got[1] is not None:
        straight = math.dist(got[0], ends[0]) + math.dist(got[1], ends[1])
        swapped = math.dist(got[0], ends[1]) + math.dist(got[1], ends[0])
        if swapped < straight:
            expected["from_m"], expected["to_m"] = ends[1], ends[0]
        return
    for q, point in (("from_m", got[0]), ("to_m", got[1])):
        if point is not None:
            expected[q] = min(ends, key=lambda e, p=point: math.dist(e, p))


def compare(
    plan: dict,
    photo_id: str,
    element_id: str,
    measured: dict[str, Any],
    uncertainty_cm: float,
) -> Comparison:
    """Compare one element's measurements with the plan. Raises BadObservation on bad input."""
    if not isinstance(photo_id, str) or not PHOTO_ID.match(photo_id):
        raise BadObservation("photo_id is not an id")
    u = _number(uncertainty_cm, "uncertainty_cm")
    if not 0 <= u <= MAX_UNCERTAINTY_CM:
        raise BadObservation(f"uncertainty_cm must be 0..{MAX_UNCERTAINTY_CM:g}")
    found = plan_elements(plan).get(element_id) if isinstance(element_id, str) else None
    if found is None:
        raise BadObservation("element_id is not in the plan")
    kind, element = found
    shapes = QUANTITIES[kind]
    if not isinstance(measured, dict) or not measured:
        raise BadObservation("nothing was measured")
    unknown = sorted(set(measured) - set(shapes))
    if unknown:
        raise BadObservation(f"{kind} has no quantity {unknown[0]!r}")

    expected: dict[str, Any] = {}
    observed: dict[str, Any] = {}
    for q in sorted(measured):
        observed[q] = _observed(shapes[q], measured[q], q)
        expected[q] = expected_value(kind, element, q)
    if kind == "wall":
        _pair_wall_ends(element, observed, expected)
    # Float noise (1.5 - 1.34 = 0.15999...) must not decide a threshold: 1e-6 cm is plenty.
    raw = {q: round(_difference_cm(expected[q], observed[q]), 6) for q in sorted(measured)}
    diffs = {q: round(d, 1) for q, d in raw.items()}  # for display; severity uses ``raw``

    policy = SEVERITY_POLICY[kind]
    offset = max(diffs.values())
    low = policy.severity(max(d - u for d in raw.values()))
    # The far end must pass a threshold, not touch it (0 +- 1 cm is not "could be 1 cm off").
    high = policy.severity(max(d + u for d in raw.values()) - FAR_END_MARGIN_CM)
    common = {"element_id": element_id, "kind": kind, "offset_cm": offset, "differences_cm": diffs}
    if low is None:
        verdict: Verdict = "inconclusive" if high is not None else "within_policy"
        return Comparison(verdict=verdict, could_be=high, **common)
    deviation = {
        "photo_id": photo_id,
        "element_id": element_id,
        "expected": expected,
        "observed": observed,
        "offset_cm": offset,
        "severity": low,
        "status": "open",
    }
    could_be = high if high is not None and RANK[high] > RANK[low] else None
    return Comparison(verdict="deviation", deviation=deviation, could_be=could_be, **common)
