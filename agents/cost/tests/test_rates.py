"""Rate benchmarks seeded from the MCGM 2018 schedule of rates."""

from __future__ import annotations

import json

import pytest

from agents.cost import rates
from agents.cost.boq import takeoff
from agents.cost.sample import FIXTURES


def test_every_seed_rate_is_cited_and_positive():
    seed = rates.load_seed()
    assert seed.city == "mumbai"
    assert seed.url.startswith("https://portal.mcgm.gov.in/")
    for rate in seed.rates:
        assert rate.code.startswith("R2-CS-"), rate
        assert rate.page > 0 and rate.rate_inr > 0
        assert rate.spec


def test_benchmark_range_is_the_schedule_rate_plus_or_minus_the_band():
    b = rates.benchmark("RCC slab")
    assert b is not None
    assert b["median_inr"] == 11790
    assert b["low_inr"] == pytest.approx(11790 * 0.85)
    assert b["high_inr"] == pytest.approx(11790 * 1.15)
    assert b["unit"] == "m3" and b["month"] == "2018-05"
    assert "R2-CS-CW-7-c" in b["source"] and "page 13" in b["source"]


def test_no_benchmark_for_other_cities_or_unknown_items():
    assert rates.benchmark("RCC slab", city="Pune") is None
    assert rates.benchmark("Door, 900 x 2100 mm") is None


def test_city_is_case_insensitive():
    assert rates.benchmark("RCC slab", city=" Mumbai ") is not None


def test_seed_names_only_items_the_takeoff_produces():
    plan = json.loads((FIXTURES / "plan_g1_villa.json").read_text(encoding="utf-8"))
    boq_items = {line["item"] for line in takeoff(plan)}
    seeded = {r.boq_item for r in rates.load_seed().rates}
    assert seeded <= boq_items, seeded - boq_items


def test_notes_state_the_band_and_that_rates_are_not_escalated():
    text = " ".join(rates.notes())
    assert "15%" in text and "not escalated" in text and "2018-05-01" in text


def test_a_bad_seed_is_refused(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text(
        json.dumps(
            {
                "source": {"title": "t", "url": "u", "operative_from": "d", "terms": "x"},
                "city": "mumbai",
                "month": "2018-05",
                "rates": [
                    {
                        "boq_item": "RCC slab",
                        "unit": "m3",
                        "rate_inr": -1,
                        "code": "c",
                        "page": 1,
                        "spec": "s",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(rates.SeedError):
        rates.load_seed(bad)
