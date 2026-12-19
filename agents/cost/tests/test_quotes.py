"""Quote checking: units, matching, Textract tables and the overpriced flags, worked by hand."""

from __future__ import annotations

import json

import pytest

from agents.cost import quotes
from agents.cost.boq import takeoff
from agents.cost.sample import FIXTURES

BOQ = takeoff(json.loads((FIXTURES / "plan_2bhk.json").read_text(encoding="utf-8")))
BOQ_BY_ITEM = {line["item"]: line for line in BOQ}


def line(description, unit, quantity, rate, amount=None, line_no=1):
    raw = {
        "line_no": line_no,
        "description": description,
        "unit": unit,
        "quantity": quantity,
        "rate_inr": rate,
    }
    if amount is not None:
        raw["amount_inr"] = amount
    return raw


def check_one(raw):
    return quotes.check_quote({"lines": [raw]}, BOQ)["lines"][0]


# --- units --------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("unit", "base", "factor"),
    [
        ("Cum", ("m3"), 1.0),
        ("cu.m.", ("m3"), 1.0),
        ("Sq.M", ("m2"), 1.0),
        ("sqft", ("m2"), 0.09290304),
        ("Brass", ("m3"), 2.8316846592),
        ("Nos.", ("nos"), 1.0),
        ("MT", ("t"), 1.0),
        ("kg", ("t"), 0.001),
    ],
)
def test_units_are_normalised(unit, base, factor):
    got = quotes.normalise_unit(unit)
    assert got is not None
    assert got[0] == base
    assert got[1] == pytest.approx(factor)


def test_unknown_unit_is_none():
    assert quotes.normalise_unit("lump sum") is None


# --- matching -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("description", "item"),
    [
        ("RCC M20 in columns including shuttering, excluding steel", "RCC columns"),
        ("RCC lintels over doors and windows", "RCC lintels"),
        ("RCC roof slab", "RCC slab"),
        ("230 mm brick masonry in CM 1:6", "Brick masonry, 230 mm walls"),
        ('9" brickwork', "Brick masonry, 230 mm walls"),
        ("Half brick partition wall", "Brick masonry, 115 mm walls"),
        ("20 mm external plaster with waterproofing compound", "External plaster on walls"),
        ("Internal plaster 12 mm", "Internal plaster on walls"),
        ("Ceiling plaster 6 mm", "Ceiling plaster"),
        ("Anti-skid ceramic tiles in toilet", "Flooring, toilets and wet areas"),
        ("Vitrified tile flooring 600 x 600", "Flooring, other rooms"),
        ("Exterior acrylic paint", "Exterior paint"),
        ("Emulsion paint on ceilings", "Interior paint, ceilings"),
        ("Emulsion on interior walls", "Interior paint, walls"),
    ],
)
def test_descriptions_match_boq_items(description, item):
    assert quotes.match_item(description) == (item, "", "")


@pytest.mark.parametrize(
    ("description", "status"),
    [
        ("Steel reinforcement Fe500 for slab", "not_in_boq"),
        ("TMT bars for columns", "not_in_boq"),
        ("RCC footings", "not_in_boq"),
        ("Terrace waterproofing", "not_in_boq"),
        ("Flush doors 900 x 2100", "no_benchmark"),
        ("Brickwork in CM 1:6", "no_match"),  # thickness not given: never guessed
        ("Plaster", "no_match"),
        ("Site cleaning", "no_match"),
    ],
)
def test_lines_that_are_not_checked_say_why(description, status):
    item, got, reason = quotes.match_item(description)
    assert item is None and got == status and reason


# --- checking -----------------------------------------------------------------------------------


def test_rate_above_range_reports_the_gap_worked_by_hand():
    # RCC slab benchmark: median 11,790, high 11,790 x 1.15 = 13,558.50 per m3.
    out = check_one(line("RCC slab", "cum", 15.6, 14800))
    assert out["status"] == "above_range"
    assert out["gap_inr_per_unit"] == pytest.approx(14800 - 13558.5)
    assert out["gap_inr"] == pytest.approx((14800 - 13558.5) * 15.6, abs=0.01)
    assert out["gap_pct"] == pytest.approx(round(1241.5 / 13558.5 * 100, 1))
    assert out["over_median_inr"] == pytest.approx((14800 - 11790) * 15.6, abs=0.01)
    assert out["benchmark"]["median_in_quote_unit"] == pytest.approx(11790)


def test_rate_in_sqft_is_converted_before_comparing():
    # Internal plaster benchmark 268 per m2 (high 308.20). Rs 30 per sq ft is Rs 322.92 per m2.
    out = check_one(line("12 mm internal plaster", "sqft", 1000, 30))
    assert out["benchmark"]["rate_in_benchmark_unit"] == pytest.approx(30 / 0.09290304, abs=0.01)
    assert out["status"] == "above_range"
    # The counter rate is stated per sq ft, as the contractor quoted it.
    assert out["benchmark"]["median_in_quote_unit"] == pytest.approx(268 * 0.09290304, abs=0.01)


def test_half_brick_quoted_per_m3_is_compared_per_m2_via_wall_thickness():
    # Benchmark 781 per m2 of 115 mm wall = 6,791.30 per m3; high 898.15 per m2.
    out = check_one(line("115 mm brick masonry", "cum", 9.29, 7000))
    assert out["benchmark"]["unit"] == "m2"
    assert out["benchmark"]["rate_in_benchmark_unit"] == pytest.approx(7000 * 0.115)
    assert out["status"] == "within_range"
    assert out["quantity_check"]["status"] == "ok"


def test_rate_below_range_is_reported_not_flagged():
    out = check_one(line("RCC slab", "cum", 15.57, 9000))
    assert out["status"] == "below_range"
    assert "gap_inr" not in out


def test_quantity_more_than_15_percent_over_the_boq_is_reported():
    boq_qty = BOQ_BY_ITEM["Flooring, other rooms"]["quantity"]
    out = check_one(line("Vitrified flooring", "sqm", round(boq_qty * 1.2, 2), 1600))
    assert out["quantity_check"]["status"] == "over"
    assert out["quantity_check"]["diff_pct"] == pytest.approx(20.0, abs=0.1)


def test_amount_that_is_not_rate_times_quantity_is_caught():
    assert check_one(line("RCC slab", "cum", 10, 12000, amount=125000))["arithmetic_ok"] is False
    assert check_one(line("RCC slab", "cum", 10, 12000, amount=120000))["arithmetic_ok"] is True


def test_unknown_unit_and_bad_numbers_are_not_checked():
    assert check_one(line("RCC slab", "lump sum", 1, 100000))["status"] == "unit_mismatch"
    assert check_one(line("RCC slab", "nos", 3, 100000))["status"] == "unit_mismatch"
    assert check_one(line("RCC slab", "cum", 0, 12000))["status"] == "bad_line"
    assert check_one(line("RCC slab", "cum", 10, "call us"))["status"] == "bad_line"


def test_indian_number_formats_are_read():
    out = check_one(line("RCC slab", "cum", "15.6", "Rs. 14,800/-", amount="₹ 2,30,880"))
    assert out["rate_inr"] == 14800 and out["amount_inr"] == 230880
    assert out["arithmetic_ok"] is True


def test_other_city_has_no_benchmark():
    out = quotes.check_quote({"lines": [line("RCC slab", "cum", 10, 12000)]}, BOQ, city="pune")[
        "lines"
    ][0]
    assert out["status"] == "no_benchmark"


@pytest.mark.parametrize(
    "bad",
    [None, [], [{"description": ""}], [{"description": "x" * 501}], "lines"],
)
def test_bad_quotes_are_refused(bad):
    with pytest.raises(quotes.BadQuote):
        quotes.check_quote({"lines": bad}, BOQ)


def test_too_many_lines_are_refused():
    with pytest.raises(quotes.BadQuote):
        quotes.check_quote({"lines": [line("RCC slab", "cum", 1, 1)] * 201}, BOQ)


def test_sample_quote_flags_three_lines():
    sample = json.loads((FIXTURES / "quote_sample.json").read_text(encoding="utf-8"))
    check = quotes.check_quote(sample, BOQ)
    flagged = [c["line_no"] for c in check["lines"] if c["status"] == "above_range"]
    assert flagged == [2, 5, 11]
    assert check["totals"]["above_range"] == 3
    assert check["totals"]["arithmetic_errors"] == 1
    assert check["totals"]["quantity_off"] == 1


# --- BOQ stage ----------------------------------------------------------------------------------


def test_matched_line_carries_its_boq_stage():
    assert check_one(line("RCC slab", "cum", 15.6, 14800))["boq_stage"] == "structure"
    unit = check_one(line("RCC slab", "lump sum", 1, 100000))
    assert unit["status"] == "unit_mismatch"
    assert unit["boq_stage"] == "structure"


def test_unmatched_and_bad_lines_have_no_stage():
    for raw in (
        line("Waterproofing of terrace", "sqm", 45, 650),
        line("RCC slab", "cum", 0, 12000),
    ):
        out = check_one(raw)
        assert "boq_stage" in out
        assert out["boq_stage"] is None


def test_item_missing_from_this_boq_has_no_stage():
    boq = [item for item in BOQ if item["item"] != "RCC columns"]
    out = quotes.check_quote({"lines": [line("RCC columns", "cum", 1, 12000)]}, boq)["lines"][0]
    assert out["boq_item"] == "RCC columns"
    assert out["boq_stage"] is None


# --- Textract -----------------------------------------------------------------------------------


def _textract(rows):
    """A minimal AnalyzeDocument response with one table, in Textract's block shape."""
    blocks = [{"Id": "t", "BlockType": "TABLE", "Relationships": [{"Type": "CHILD", "Ids": []}]}]
    for r, row in enumerate(rows, start=1):
        for c, text in enumerate(row, start=1):
            cell_id, word_ids = f"c{r}-{c}", []
            for w, word in enumerate(text.split()):
                word_ids.append(f"w{r}-{c}-{w}")
                blocks.append({"Id": word_ids[-1], "BlockType": "WORD", "Text": word})
            cell = {"Id": cell_id, "BlockType": "CELL", "RowIndex": r, "ColumnIndex": c}
            if word_ids:
                cell["Relationships"] = [{"Type": "CHILD", "Ids": word_ids}]
            blocks.append(cell)
            blocks[0]["Relationships"][0]["Ids"].append(cell_id)
    return {"Blocks": blocks}


def test_textract_table_becomes_quote_lines():
    response = _textract(
        [
            ["Sr", "Particulars", "Unit", "Qty", "Rate", "Amount"],
            ["", "STRUCTURE", "", "", "", ""],
            ["1", "RCC roof slab M20", "cum", "15.6", "14,800", "2,30,880"],
            ["2", "Half brick partition", "sqm", "81", "1050", "85,050"],
            ["", "Total", "", "", "", "3,15,930"],
        ]
    )
    lines = quotes.lines_from_textract(response)
    assert [(ln["line_no"], ln["description"], ln["unit"]) for ln in lines] == [
        (1, "RCC roof slab M20", "cum"),
        (2, "Half brick partition", "sqm"),
    ]
    check = quotes.check_quote({"lines": lines}, BOQ)
    assert [c["status"] for c in check["lines"]] == ["above_range", "above_range"]


def test_table_without_a_rate_header_gives_no_lines():
    assert quotes.lines_from_textract(_textract([["Name", "Phone"], ["A", "1"]])) == []


def test_header_prefers_description_over_item_no():
    from agents.cost.quotes import lines_from_rows

    rows = [
        ["Item No.", "Description of work", "Unit", "Qty", "Rate", "Amount"],
        ["1", "RCC slab M20", "cum", "10", "9000", "90000"],
    ]
    assert lines_from_rows(rows)[0]["description"] == "RCC slab M20"


def test_non_finite_numbers_are_rejected():
    from agents.cost.quotes import _num

    assert _num("inf") is None
    assert _num("1e999") is None
    assert _num(float("nan")) is None
    assert _num("Rs. 1,200/-") == 1200.0


def test_exclusion_clause_with_digits_is_stripped():
    from agents.cost.quotes import match_item

    assert match_item("RCC slab M20 excluding Fe500 steel")[0] == "RCC slab"
