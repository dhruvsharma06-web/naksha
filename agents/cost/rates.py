"""Market rate benchmarks for BOQ items, seeded from a public schedule of rates.

A schedule of rates (SOR) gives one estimating rate per item. A quote is judged against a range
around it: ``low = rate x (1 - RANGE_BAND)``, ``high = rate x (1 + RANGE_BAND)``, with the SOR rate
as the median. The band is Naksha's assumption, not part of the source, and is reported with
every benchmark so the owner can see it.

The seed (``rates/mumbai_mcgm_usor_2018.json``) holds MCGM's 2018 rates, cited by item code and
page. They are not escalated to today's prices: ``ESCALATION`` stays 1.0 until a cited cost index
is supplied, and every benchmark says which year its prices are from.

Shape returned for one item matches the PRD's RateBenchmark entity:
``{item, unit, city, month, low_inr, median_inr, high_inr, source}``.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

RATES_DIR = Path(__file__).resolve().parent / "rates"
DEFAULT_SEED = RATES_DIR / "mumbai_mcgm_usor_2018.json"

# Naksha's assumptions, shown next to every benchmark.
RANGE_BAND = 0.15
RANGE_BAND_NOTE = (
    "The market range is the schedule rate plus or minus 15%. This band is Naksha's assumption, "
    "not part of the schedule."
)
ESCALATION = 1.0
ESCALATION_NOTE = (
    "Rates are the schedule's own prices, not escalated to today. A cited cost index is needed "
    "before they can be raised."
)


@dataclass(frozen=True)
class ScheduleRate:
    boq_item: str
    unit: str
    rate_inr: float
    code: str
    page: int
    spec: str
    thickness_m: float | None = None


@dataclass(frozen=True)
class Seed:
    city: str
    month: str
    title: str
    url: str
    operative_from: str
    terms: str
    rates: tuple[ScheduleRate, ...]


class SeedError(ValueError):
    """The rates file is missing a field or has a bad value."""


def _rate(raw: dict[str, Any]) -> ScheduleRate:
    try:
        rate = ScheduleRate(
            boq_item=str(raw["boq_item"]),
            unit=str(raw["unit"]),
            rate_inr=float(raw["rate_inr"]),
            code=str(raw["code"]),
            page=int(raw["page"]),
            spec=str(raw["spec"]),
            thickness_m=float(raw["thickness_m"]) if raw.get("thickness_m") is not None else None,
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise SeedError(f"bad rate entry {raw!r}: {exc}") from exc
    if rate.rate_inr <= 0:
        raise SeedError(f"rate for {rate.boq_item} must be positive")
    if rate.unit not in {"m3", "m2", "nos", "t", "m"}:
        raise SeedError(f"unknown unit {rate.unit!r} for {rate.boq_item}")
    return rate


@cache
def load_seed(path: Path = DEFAULT_SEED) -> Seed:
    data = json.loads(path.read_text(encoding="utf-8"))
    try:
        src = data["source"]
        rates = tuple(_rate(r) for r in data["rates"])
        seed = Seed(
            city=str(data["city"]).lower(),
            month=str(data["month"]),
            title=str(src["title"]),
            url=str(src["url"]),
            operative_from=str(src["operative_from"]),
            terms=str(src["terms"]),
            rates=rates,
        )
    except KeyError as exc:
        raise SeedError(f"rates file {path.name} is missing {exc}") from exc
    items = [r.boq_item for r in rates]
    if len(items) != len(set(items)):
        raise SeedError(f"rates file {path.name} lists a BOQ item twice")
    return seed


def citation(seed: Seed, rate: ScheduleRate) -> str:
    return f"MCGM Unified Schedule of Rates 2018 (Building), item {rate.code}, page {rate.page}"


def benchmark(item: str, city: str = "mumbai", seed: Seed | None = None) -> dict[str, Any] | None:
    """The benchmark range for one BOQ item, or None when the seed has no rate for it."""
    seed = seed or load_seed()
    if city.strip().lower() != seed.city:
        return None
    rate = next((r for r in seed.rates if r.boq_item == item), None)
    if rate is None:
        return None
    median = rate.rate_inr * ESCALATION
    return {
        "item": rate.boq_item,
        "unit": rate.unit,
        "city": seed.city,
        "month": seed.month,
        "low_inr": round(median * (1 - RANGE_BAND), 2),
        "median_inr": round(median, 2),
        "high_inr": round(median * (1 + RANGE_BAND), 2),
        "source": citation(seed, rate),
        "source_url": seed.url,
        "spec": rate.spec,
        "thickness_m": rate.thickness_m,
    }


def notes(seed: Seed | None = None) -> list[str]:
    seed = seed or load_seed()
    return [
        f"Benchmarks are {seed.title}, operative from {seed.operative_from}. {seed.terms}",
        RANGE_BAND_NOTE,
        ESCALATION_NOTE,
    ]
