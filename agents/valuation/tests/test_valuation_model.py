"""Valuation maths: listings, features, both methods and the option impacts, worked by hand."""

from __future__ import annotations

import json
import math
from pathlib import Path

import pytest

from agents.valuation.features import DesignFeatures, design_features, floor_geoms
from agents.valuation.listings import BadListings, Listing, parse_listings
from agents.valuation.model import NoEstimate, estimate, fit, t_quantile
from agents.valuation.options import DEFAULT_BEDROOM_M2, bedroom_area, design_options

FIXTURES = Path(__file__).resolve().parents[3] / "fixtures"


def plan(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def listing(i: int, area: float, bedrooms: int, bathrooms: int, price: float, **kw) -> Listing:
    return Listing(
        id=f"L{i}",
        kind=kw.get("kind", "rent"),
        locality=kw.get("locality", "Andheri"),
        carpet_area_m2=area,
        bedrooms=bedrooms,
        bathrooms=bathrooms,
        price_inr=price,
        source="entered by the owner",
    )


def raw(**over) -> dict:
    base = {
        "kind": "rent",
        "locality": "Andheri",
        "carpet_area_m2": 60,
        "bedrooms": 2,
        "bathrooms": 1,
        "price_inr": 30000,
        "source": "owner",
    }
    return {**base, **over}


# --- listings -------------------------------------------------------------------------------


def test_good_listings_are_read_and_bad_ones_say_why():
    good, rejected = parse_listings(
        [
            raw(id="a"),
            raw(kind="lease"),
            raw(carpet_area_m2=600 * 10.0),  # an area typed in sq ft by mistake
            raw(price_inr=3_00_00_000),  # a sale price typed as a rent
            raw(source=" "),
            raw(bedrooms=True),
            raw(price_inr=float("inf")),
            "not an object",
        ]
    )
    assert [x.id for x in good] == ["a"]
    reasons = [r["reason"] for r in rejected]
    assert [r["index"] for r in rejected] == [2, 3, 4, 5, 6, 7, 8]
    assert reasons[0] == "kind must be rent or sale"
    assert reasons[1].startswith("carpet_area_m2")
    assert reasons[2].startswith("price_inr for rent")
    assert reasons[3].startswith("source")
    assert reasons[4].startswith("bedrooms")
    assert reasons[5].startswith("price_inr")
    assert reasons[6] == "not an object"


@pytest.mark.parametrize("bad", [None, {}, "x", [raw()] * 501])
def test_listings_must_be_a_short_list(bad):
    with pytest.raises(BadListings):
        parse_listings(bad)


def test_missing_id_gets_its_position():
    good, _ = parse_listings([raw(), raw()])
    assert [x.id for x in good] == ["L1", "L2"]


# --- features -------------------------------------------------------------------------------


def test_2bhk_features_sum_clear_room_areas():
    floors = floor_geoms(plan("plan_2bhk.json"))
    areas = [r.area for f in floors for r in f.rooms]
    f = design_features(plan("plan_2bhk.json"))
    assert f.carpet_area_m2 == round(sum(areas), 2)  # no open-air rooms in this plan
    assert (f.bedrooms, f.bathrooms, f.floors) == (2, 1, 1)


def test_villa_features_count_both_floors():
    f = design_features(plan("plan_g1_villa.json"))
    assert (f.bedrooms, f.bathrooms, f.floors) == (4, 2, 2)


# --- price per m2 ---------------------------------------------------------------------------


def test_price_per_m2_with_few_listings_worked_by_hand():
    # 500, 600 and 700 rupees per m2
    listings = [
        listing(1, 50, 1, 1, 25000),
        listing(2, 60, 2, 1, 36000),
        listing(3, 80, 2, 2, 56000),
    ]
    design = DesignFeatures(carpet_area_m2=70, bedrooms=2, bathrooms=1, floors=1)
    est = estimate(listings, "rent", "andheri ", design)  # locality: case and spaces ignored
    assert est["method"] == "price_per_m2"
    assert (est["middle_inr"], est["low_inr"], est["high_inr"]) == (42000, 35000, 49000)
    assert est["basis"]["listings"] == 3
    assert est["basis"]["sources"] == ["entered by the owner"]
    assert any("price per m2 only" in n for n in est["notes"])


def test_too_few_listings_give_no_estimate_with_the_reason():
    listings = [listing(1, 50, 1, 1, 25000), listing(2, 60, 2, 1, 36000, locality="Bandra")]
    design = DesignFeatures(70, 2, 1, 1)
    est = estimate(listings, "rent", "Andheri", design)
    assert est == {"kind": "rent", "available": False, "reason": est["reason"]}
    assert "1 rent listing(s) in Andheri" in est["reason"]
    with pytest.raises(NoEstimate):
        fit(listings, "sale", None)


# --- regression -----------------------------------------------------------------------------


def exact_listings(n: int = 10) -> list[Listing]:
    """price = 400 x area^1.0 x 1.05^bedrooms x 1.02^bathrooms, plus small known noise."""
    noise = [0.03, -0.02, 0.01, -0.04, 0.02, 0.0, -0.01, 0.04, -0.03, 0.0, 0.02, -0.02]
    out = []
    for i in range(n):
        area = 40 + 12 * i
        bed = 1 + i % 3
        bath = 1 + i % 2
        price = 400 * area * 1.05**bed * 1.02**bath * math.exp(noise[i])
        out.append(listing(i, area, bed, bath, round(price)))
    return out


def test_regression_recovers_the_area_effect_and_brackets_the_truth():
    f = fit(exact_listings(), "rent", None)
    assert f.method == "regression"
    assert f.names == ("log_area", "bedrooms", "bathrooms")
    assert f.coef[1] == pytest.approx(1.0, abs=0.1)  # elasticity of rent to area
    assert f.r2 > 0.98
    design = DesignFeatures(100, 2, 1, 1)
    p = f.predict(design)
    truth = 400 * 100 * 1.05**2 * 1.02
    assert p["low_inr"] < truth < p["high_inr"]
    assert p["low_inr"] < p["middle_inr"] < p["high_inr"]


def test_feature_that_never_varies_is_left_out_and_named():
    same_beds = [
        listing(i, 40 + 10 * i, 2, 1 + i % 2, 500 * (40 + 10 * i) * (1 + 0.01 * (i % 3)))
        for i in range(9)
    ]
    est = estimate(same_beds, "rent", None, DesignFeatures(80, 2, 1, 1))
    assert est["method"] == "regression"
    assert any("bedrooms" in n and "does not vary" in n for n in est["notes"])


def test_design_outside_listed_areas_is_noted():
    est = estimate(exact_listings(), "rent", None, DesignFeatures(400, 3, 2, 1))
    assert any("outside the listed areas" in n for n in est["notes"])


def test_t_quantile_uses_the_smaller_df_between_rows():
    assert t_quantile(4) == 1.533
    assert t_quantile(11) == 1.372  # between 10 and 12: the df 10 value, the wider one
    assert t_quantile(1000) == 1.289


# --- options ----------------------------------------------------------------------------------


def test_extra_bedroom_adds_the_average_bedroom_area():
    floors = floor_geoms(plan("plan_2bhk.json"))
    beds = [r.area for f in floors for r in f.rooms if r.type == "bedroom"]
    area, why = bedroom_area(floors)
    assert area == round(sum(beds) / 2, 2)
    assert "2 bedroom(s)" in why
    assert bedroom_area([])[0] == DEFAULT_BEDROOM_M2


def test_options_are_ranges_and_single_floor_cannot_let_a_ground_floor():
    floors = floor_geoms(plan("plan_2bhk.json"))
    design = design_features(plan("plan_2bhk.json"))
    opts = design_options(floors, design, exact_listings(), None)
    rent_bed = next(o for o in opts if o["option"] == "extra_bedroom" and o["kind"] == "rent")
    assert rent_bed["low_inr"] < rent_bed["middle_inr"] < rent_bed["high_inr"]
    assert rent_bed["middle_inr"] > 0
    sale_bed = next(o for o in opts if o["option"] == "extra_bedroom" and o["kind"] == "sale")
    assert sale_bed["available"] is False  # no sale listings given
    ground = next(o for o in opts if o["option"] == "rentable_ground_floor")
    assert ground == {
        "option": "rentable_ground_floor",
        "label": ground["label"],
        "kind": "rent",
        "available": False,
        "reason": "the design has one floor",
    }


def test_rentable_ground_floor_adds_two_rents_less_the_whole():
    floors = floor_geoms(plan("plan_g1_villa.json"))
    design = design_features(plan("plan_g1_villa.json"))
    listings = exact_listings()
    opt = next(
        o
        for o in design_options(floors, design, listings, None)
        if o["option"] == "rentable_ground_floor"
    )
    f = fit(listings, "rent", None)
    from agents.valuation.features import features_of

    whole = f.predict(design)["middle_inr"]
    g = f.predict(features_of(floors[:1]))
    u = f.predict(features_of(floors[1:]))
    assert opt["middle_inr"] == g["middle_inr"] + u["middle_inr"] - whole
    assert opt["low_inr"] == g["low_inr"] + u["low_inr"] - whole
    assert (
        opt["change"]["ground_floor"]["bedrooms"] + opt["change"]["upper_floors"]["bedrooms"]
        == design.bedrooms
    )
