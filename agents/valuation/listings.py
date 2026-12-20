"""Comparable listings: the only data the valuation uses.

PRD F8.1 allows only data the team has the right to use: public datasets or listings the user
enters. Naksha has no licensed rent or price dataset yet, so every estimate is built from listings
the owner (or a broker for them) types in. Nothing here fetches or scrapes listings.

A listing is ``{id?, kind, locality, carpet_area_m2, bedrooms, bathrooms, price_inr, source,
floor?, age_years?}``. ``kind`` is ``rent`` (price per month) or ``sale`` (total price).
``source`` says who entered it or where it came from, so every estimate can name its data.
Bad listings are not dropped silently: ``parse_listings`` returns them with a reason.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

MAX_LISTINGS = 500
MAX_TEXT_CHARS = 120
KINDS = ("rent", "sale")
# Plausible bounds, to catch typing slips (a rent typed as a sale price, an area in sq ft).
PRICE_BOUNDS_INR = {"rent": (1_000.0, 50_00_000.0), "sale": (1_00_000.0, 500_00_00_000.0)}
AREA_BOUNDS_M2 = (10.0, 2_000.0)
MAX_ROOMS = 12
MAX_FLOOR = 200


class BadListings(ValueError):
    """The listings payload is not a list of objects."""


@dataclass(frozen=True)
class Listing:
    id: str
    kind: str
    locality: str
    carpet_area_m2: float
    bedrooms: int
    bathrooms: int
    price_inr: float
    source: str
    floor: int | None = None
    age_years: float | None = None


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) else None


def _count(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value if 0 <= value <= MAX_ROOMS else None


def _text(value: Any) -> str | None:
    if not isinstance(value, str) or not value.strip() or len(value) > MAX_TEXT_CHARS:
        return None
    return " ".join(value.split())


def parse_listing(raw: Any, index: int) -> Listing | str:
    """A ``Listing``, or the reason it cannot be used."""
    if not isinstance(raw, dict):
        return "not an object"
    kind = raw.get("kind")
    if kind not in KINDS:
        return "kind must be rent or sale"
    locality = _text(raw.get("locality"))
    if locality is None:
        return f"locality must be text of 1 to {MAX_TEXT_CHARS} characters"
    source = _text(raw.get("source"))
    if source is None:
        return "source must say who entered the listing or where it came from"
    area = _number(raw.get("carpet_area_m2"))
    if area is None or not AREA_BOUNDS_M2[0] <= area <= AREA_BOUNDS_M2[1]:
        return f"carpet_area_m2 must be {AREA_BOUNDS_M2[0]:g} to {AREA_BOUNDS_M2[1]:g}"
    bedrooms, bathrooms = _count(raw.get("bedrooms")), _count(raw.get("bathrooms"))
    if bedrooms is None or bathrooms is None:
        return f"bedrooms and bathrooms must be whole numbers 0 to {MAX_ROOMS}"
    price = _number(raw.get("price_inr"))
    low, high = PRICE_BOUNDS_INR[kind]
    if price is None or not low <= price <= high:
        return f"price_inr for {kind} must be {low:,.0f} to {high:,.0f}"
    floor = raw.get("floor")
    if floor is not None and (
        isinstance(floor, bool) or not isinstance(floor, int) or not 0 <= floor <= MAX_FLOOR
    ):
        return f"floor must be a whole number 0 to {MAX_FLOOR}"
    age = raw.get("age_years")
    if age is not None and ((a := _number(age)) is None or not 0 <= a <= 150):
        return "age_years must be 0 to 150"
    listing_id = raw.get("id")
    return Listing(
        id=listing_id if isinstance(listing_id, str) and listing_id.strip() else f"L{index}",
        kind=kind,
        locality=locality,
        carpet_area_m2=area,
        bedrooms=bedrooms,
        bathrooms=bathrooms,
        price_inr=price,
        source=source,
        floor=floor,
        age_years=_number(age),
    )


def parse_listings(raw: Any) -> tuple[list[Listing], list[dict[str, Any]]]:
    """Usable listings, and the rejected ones as ``{index, id, reason}`` (index counts from 1)."""
    if not isinstance(raw, list):
        raise BadListings("listings must be a list")
    if len(raw) > MAX_LISTINGS:
        raise BadListings(f"at most {MAX_LISTINGS} listings")
    good: list[Listing] = []
    rejected: list[dict[str, Any]] = []
    for i, item in enumerate(raw, start=1):
        parsed = parse_listing(item, i)
        if isinstance(parsed, Listing):
            good.append(parsed)
        else:
            item_id = item.get("id") if isinstance(item, dict) else None
            rejected.append({"index": i, "id": item_id, "reason": parsed})
    return good, rejected


def same_locality(a: str, b: str) -> bool:
    return a.strip().casefold() == b.strip().casefold()
