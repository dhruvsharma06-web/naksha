"""Check a contractor's quote against the plan's BOQ and market rate benchmarks.

Pure code, no model. Steps for each quote line:
1. Normalise its unit (sq ft, cft and brass are converted to metric).
2. Match its description to a BOQ item with keyword rules. A line that cannot be matched with
   confidence is reported as ``no_match`` with the reason, never guessed.
3. Convert its rate and quantity to the benchmark's unit and compare the rate with the range from
   ``rates.benchmark``. A rate above the top of the range is ``above_range``; the gap is reported in
   rupees per unit, in rupees for the line, and in percent of the top of the range.
4. Compare its quantity with the BOQ: more than 15% off is reported (PRD F2: BOQ within 15%).
5. Check its arithmetic: the amount should equal rate x quantity.

Each matched line carries its BOQ item's stage (``boq_stage``), or None when the item is not in
this BOQ.

Quote lines come either already structured (``QuoteLine`` dicts) or from a Textract
``AnalyzeDocument`` response with TABLES, read by ``lines_from_textract``.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from agents.cost import rates as rates_mod

QUANTITY_TOLERANCE_PCT = 15.0
MAX_LINES = 200
MAX_DESCRIPTION_CHARS = 500

# unit alias -> (base unit, how many base units one quoted unit is)
_SQFT_M2 = 0.09290304
_CFT_M3 = 0.028316846592
_UNIT_ALIASES: dict[str, tuple[str, float]] = {}
for _alias in ("m3", "cum", "cu.m", "cu m", "cubic metre", "cubic meter", "cmt", "m³"):
    _UNIT_ALIASES[_alias] = ("m3", 1.0)
for _alias in ("m2", "sqm", "sq.m", "sq m", "square metre", "square meter", "smt", "m²"):
    _UNIT_ALIASES[_alias] = ("m2", 1.0)
for _alias in ("sqft", "sq.ft", "sq ft", "sft", "square feet", "square foot", "ft2"):
    _UNIT_ALIASES[_alias] = ("m2", _SQFT_M2)
for _alias in ("cft", "cu.ft", "cu ft", "cubic feet", "ft3"):
    _UNIT_ALIASES[_alias] = ("m3", _CFT_M3)
# A brass is 100 cft, a unit common in Maharashtra for sand, aggregate and masonry.
_UNIT_ALIASES["brass"] = ("m3", 100 * _CFT_M3)
for _alias in ("nos", "no", "no.", "nos.", "each", "ea", "pcs", "pc", "number", "numbers"):
    _UNIT_ALIASES[_alias] = ("nos", 1.0)
for _alias in ("rmt", "rm", "r.m", "r.m.", "running metre", "running meter", "m", "metre"):
    _UNIT_ALIASES[_alias] = ("m", 1.0)
# In Indian schedules "MT" is a metric tonne.
for _alias in ("t", "mt", "tonne", "tonnes", "ton", "tons"):
    _UNIT_ALIASES[_alias] = ("t", 1.0)
_UNIT_ALIASES["kg"] = ("t", 0.001)


def normalise_unit(unit: str) -> tuple[str, float] | None:
    """``(base unit, factor)`` for a quoted unit, or None when it is not known."""
    key = re.sub(r"\s+", " ", unit.strip().lower()).rstrip(".")
    return _UNIT_ALIASES.get(key) or _UNIT_ALIASES.get(key + ".")


@dataclass(frozen=True)
class Rule:
    item: str | None  # None: recognised, but not checked (see status and reason)
    any_of: tuple[str, ...]
    also: tuple[str, ...] = ()  # at least one of these must be present too, if given
    none_of: tuple[str, ...] = ()
    reason: str = ""
    status: str = "no_match"  # for item None: no_benchmark, not_in_boq or no_match


_NOT_IN_BOQ = "not measured by the BOQ yet"
_EXCLUDED = ("excluding", "excl", "without", "except")

# Order matters: the first rule that applies wins. Lines naming a BOQ element come first, so
# "lintels over doors" is a lintel and "plaster with waterproofing compound" is plaster.
RULES: tuple[Rule, ...] = (
    Rule("Ceiling plaster", ("plaster",), also=("ceiling", "soffit")),
    Rule(
        "External plaster on walls",
        ("plaster",),
        also=("external", "exterior", "outer", "outside", "elevation"),
    ),
    Rule(
        "Internal plaster on walls", ("plaster",), also=("internal", "interior", "inner", "inside")
    ),
    Rule(None, ("plaster",), reason="the line does not say internal, external or ceiling plaster"),
    Rule(
        "Exterior paint",
        ("paint", "emulsion", "distemper"),
        also=("exterior", "external", "outside", "outer"),
    ),
    Rule("Interior paint, ceilings", ("paint", "emulsion", "distemper"), also=("ceiling",)),
    Rule(
        "Interior paint, walls",
        ("paint", "emulsion", "distemper"),
        also=("interior", "internal", "inside", "wall"),
    ),
    Rule(
        None,
        ("paint", "emulsion", "distemper"),
        reason="the line does not say interior or exterior paint",
    ),
    Rule(
        None,
        ("dado", "skirting", "wall tile", "cladding"),
        reason="wall tiling is " + _NOT_IN_BOQ,
        status="not_in_boq",
    ),
    Rule(
        "Flooring, toilets and wet areas",
        ("tile", "tiling", "flooring", "vitrified", "ceramic"),
        also=("toilet", "bath", " wc", "w.c", "wet", "antiskid", "anti-skid", "anti skid"),
    ),
    Rule("Flooring, other rooms", ("tile", "tiling", "flooring", "vitrified", "ceramic")),
    Rule(
        "Brick masonry, 115 mm walls",
        ("brick", "masonry", "b/w", "b.w"),
        also=("115", " 4.5", "4 1/2", "half brick", "half-brick", "partition"),
    ),
    Rule(
        "Brick masonry, 230 mm walls",
        ("brick", "masonry", "b/w", "b.w"),
        also=("230", "225", "9 inch", '9"', "9in", "full brick", "one brick"),
    ),
    Rule(
        None, ("brick", "masonry", "b/w", "b.w"), reason="the line does not give the wall thickness"
    ),
    Rule(
        None,
        ("steel", "reinforcement", "tmt", "rebar"),
        reason="reinforcement steel is " + _NOT_IN_BOQ,
        status="not_in_boq",
    ),
    Rule("RCC lintels", ("lintel",)),
    Rule("RCC columns", ("column", "pillar", "coloumn"), none_of=("footing",)),
    Rule("RCC slab", ("slab",)),
    Rule(
        None,
        ("door", "window", "ventilator"),
        reason="doors and windows have no schedule rate in the seed",
        status="no_benchmark",
    ),
    Rule(None, ("beam",), reason="beams are " + _NOT_IN_BOQ, status="not_in_boq"),
    Rule(
        None,
        ("footing", "foundation", "plinth", "excavat", "pcc"),
        reason="foundations are " + _NOT_IN_BOQ,
        status="not_in_boq",
    ),
    Rule(
        None,
        ("waterproof", "parapet", "plumbing", "electrical", "wiring"),
        reason=_NOT_IN_BOQ,
        status="not_in_boq",
    ),
)


def _words(text: str) -> str:
    return " " + re.sub(r"\s+", " ", text.lower()) + " "


def _has(text: str, needles: Iterable[str]) -> bool:
    return any(n in text for n in needles)


def _strip_exclusions(text: str) -> str:
    """Drop "excluding steel"-style clauses: what a line leaves out does not say what it is."""
    return re.sub(r"\b(" + "|".join(_EXCLUDED) + r")\.?\s+[a-z0-9 .\-/]+?(?=[,;()]|$)", " ", text)


def match_item(description: str) -> tuple[str | None, str, str]:
    """``(BOQ item, "", "")`` when the line matches one, else ``(None, status, reason)``."""
    text = _words(_strip_exclusions(description.lower()))
    for rule in RULES:
        if not _has(text, rule.any_of):
            continue
        if rule.none_of and _has(text, rule.none_of):
            continue
        if rule.also and not _has(text, rule.also):
            continue
        if rule.item is None:
            return None, rule.status, rule.reason
        return rule.item, "", ""
    return None, "no_match", "no BOQ item matches this description"


@dataclass(frozen=True)
class QuoteLine:
    line_no: int
    description: str
    unit: str
    quantity: float
    rate_inr: float
    amount_inr: float | None = None


class BadQuote(ValueError):
    """The quote payload is not usable."""


def _num(value: Any) -> float | None:
    """Parse 1,23,456.50 / Rs. 450/- / ₹ 1,200 into a float."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value) if math.isfinite(value) else None
    if not isinstance(value, str):
        return None
    text = value.strip().lower()
    text = re.sub(r"(rs\.?|inr|₹|/-)", "", text).replace(",", "").strip()
    try:
        number = float(text)
    except ValueError:
        return None
    return number if math.isfinite(number) else None


def parse_lines(raw_lines: Any) -> list[QuoteLine]:
    if not isinstance(raw_lines, list) or not raw_lines:
        raise BadQuote("quote.lines must be a non-empty list")
    if len(raw_lines) > MAX_LINES:
        raise BadQuote(f"a quote can have at most {MAX_LINES} lines")
    lines = []
    for i, raw in enumerate(raw_lines, start=1):
        if not isinstance(raw, dict):
            raise BadQuote(f"line {i} must be an object")
        description = raw.get("description")
        if not isinstance(description, str) or not description.strip():
            raise BadQuote(f"line {i} needs a description")
        if len(description) > MAX_DESCRIPTION_CHARS:
            raise BadQuote(
                f"line {i} description is longer than {MAX_DESCRIPTION_CHARS} characters"
            )
        unit = raw.get("unit")
        quantity = _num(raw.get("quantity"))
        rate = _num(raw.get("rate_inr"))
        amount = _num(raw.get("amount_inr")) if raw.get("amount_inr") is not None else None
        line_no = raw.get("line_no", i)
        lines.append(
            QuoteLine(
                line_no=line_no
                if isinstance(line_no, int) and not isinstance(line_no, bool)
                else i,
                description=description.strip(),
                unit=unit.strip() if isinstance(unit, str) else "",
                quantity=quantity if quantity is not None else float("nan"),
                rate_inr=rate if rate is not None else float("nan"),
                amount_inr=amount,
            )
        )
    return lines


# --- Textract -----------------------------------------------------------------------------------


def textract_tables(response: dict[str, Any]) -> list[list[list[str]]]:
    """Tables in a Textract AnalyzeDocument (TABLES) response, as rows of cell text."""
    blocks = {b["Id"]: b for b in response.get("Blocks", []) if "Id" in b}

    def children(block: dict[str, Any]) -> list[dict[str, Any]]:
        ids = [
            i
            for rel in block.get("Relationships", [])
            if rel.get("Type") == "CHILD"
            for i in rel.get("Ids", [])
        ]
        return [blocks[i] for i in ids if i in blocks]

    tables = []
    for block in blocks.values():
        if block.get("BlockType") != "TABLE":
            continue
        cells: dict[tuple[int, int], str] = {}
        for cell in children(block):
            if cell.get("BlockType") != "CELL":
                continue
            words = [w.get("Text", "") for w in children(cell) if w.get("BlockType") == "WORD"]
            cells[(cell["RowIndex"], cell["ColumnIndex"])] = " ".join(words).strip()
        if not cells:
            continue
        n_rows = max(r for r, _ in cells)
        n_cols = max(c for _, c in cells)
        tables.append(
            [[cells.get((r, c), "") for c in range(1, n_cols + 1)] for r in range(1, n_rows + 1)]
        )
    return tables


# A header naming the description outright wins over one that only says "item" or "work";
# serial-number headers ("Item No.", "Sr. No.") are never the description.
_DESCRIPTION_STRONG = ("description", "particulars")
_SERIAL = re.compile(r"\b(no|sr|s\.? ?no|sl)\b\.?")
_HEADERS = {
    "description": ("description", "particulars", "item", "work"),
    "unit": ("unit",),
    "quantity": ("qty", "quantity"),
    "rate_inr": ("rate",),
    "amount_inr": ("amount", "total"),
}


def _header_columns(row: list[str]) -> dict[str, int] | None:
    found: dict[str, int] = {}
    strong = next(
        (c for c, cell in enumerate(row) if any(n in cell.lower() for n in _DESCRIPTION_STRONG)),
        None,
    )
    if strong is not None:
        found["description"] = strong
    for col, cell in enumerate(row):
        text = cell.lower()
        if col == strong:
            continue
        for field, names in _HEADERS.items():
            if field == "description" and _SERIAL.search(text):
                continue
            if field not in found and any(n in text for n in names):
                found[field] = col
                break
    needed = {"description", "unit", "quantity", "rate_inr"}
    return found if needed <= found.keys() else None


def _read_rows(rows: list[list[str]], cols: dict[str, int]) -> list[dict[str, Any]]:
    out = []
    for data in rows:
        cell = {f: (data[c] if c < len(data) else "") for f, c in cols.items()}
        if not cell["description"].strip() or _num(cell["rate_inr"]) is None:
            continue  # sub-headings, totals and blank rows
        out.append(
            {
                "line_no": len(out) + 1,
                "description": cell["description"],
                "unit": cell["unit"],
                "quantity": cell["quantity"],
                "rate_inr": cell["rate_inr"],
                "amount_inr": cell.get("amount_inr") or None,
            }
        )
    return out


def _find_header(rows: list[list[str]]) -> tuple[int, dict[str, int]] | None:
    for h, row in enumerate(rows):
        cols = _header_columns(row)
        if cols is not None:
            return h, cols
    return None


def lines_from_rows(rows: list[list[str]]) -> list[dict[str, Any]]:
    """Quote lines from one table: finds the header row, then reads each row under it."""
    found = _find_header(rows)
    if found is None:
        return []
    h, cols = found
    return _read_rows(rows[h + 1 :], cols)


def lines_from_textract(response: dict[str, Any]) -> list[dict[str, Any]]:
    """Quote lines from every table in the response, numbered in order.

    A table without a header row of its own (a quote whose table runs onto the next page) is
    read with the previous table's columns when it has the same number of columns.
    """
    lines: list[dict[str, Any]] = []
    last: tuple[int, dict[str, int]] | None = None  # (column count, header columns)
    for table in textract_tables(response):
        width = max((len(r) for r in table), default=0)
        found = _find_header(table)
        if found is not None:
            h, cols = found
            rows = table[h + 1 :]
            last = (width, cols)
        elif last is not None and last[0] == width:
            rows, cols = table, last[1]
        else:
            continue
        for line in _read_rows(rows, cols):
            lines.append({**line, "line_no": len(lines) + 1})
    return lines


# --- Checking -----------------------------------------------------------------------------------


def _convert(
    value_per_base: float, base: str, target: str, thickness_m: float | None, *, rate: bool
) -> float | None:
    """Convert a quantity (rate=False) or a rate (rate=True) between m2 and m3 by wall thickness."""
    if base == target:
        return value_per_base
    if thickness_m and {base, target} == {"m2", "m3"}:
        if base == "m2":  # to m3
            return value_per_base / thickness_m if rate else value_per_base * thickness_m
        return value_per_base * thickness_m if rate else value_per_base / thickness_m
    return None


def _r(x: float) -> float:
    return round(x, 2)


def check_line(
    line: QuoteLine, boq: dict[str, dict[str, Any]], city: str, seed: rates_mod.Seed
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "line_no": line.line_no,
        "description": line.description,
        "unit": line.unit,
        "quantity": line.quantity,
        "rate_inr": line.rate_inr,
        "amount_inr": line.amount_inr,
        "boq_item": None,
        "boq_stage": None,
        "benchmark": None,
        "quantity_check": None,
        "arithmetic_ok": None,
    }
    if not (line.quantity > 0 and line.rate_inr > 0):
        return {**out, "status": "bad_line", "reason": "rate and quantity must be positive numbers"}

    expected = line.rate_inr * line.quantity
    if line.amount_inr is not None:
        out["arithmetic_ok"] = abs(line.amount_inr - expected) <= max(1.0, 0.005 * expected)

    item, status, reason = match_item(line.description)
    if item is None:
        return {**out, "status": status, "reason": reason}
    out["boq_item"] = item
    boq_line = boq.get(item)
    out["boq_stage"] = boq_line["stage"] if boq_line is not None else None

    unit = normalise_unit(line.unit)
    if unit is None:
        return {**out, "status": "unit_mismatch", "reason": f"unknown unit {line.unit!r}"}
    base, factor = unit
    qty_base = line.quantity * factor
    rate_base = line.rate_inr / factor

    bench = rates_mod.benchmark(item, city, seed)

    # Quantity against the BOQ, in the BOQ's unit.
    if boq_line is not None:
        thickness = bench["thickness_m"] if bench else None
        qty_boq = _convert(qty_base, base, boq_line["unit"], thickness, rate=False)
        if qty_boq is not None and boq_line["quantity"] > 0:
            diff = (qty_boq - boq_line["quantity"]) / boq_line["quantity"] * 100
            out["quantity_check"] = {
                "boq_quantity": boq_line["quantity"],
                "boq_unit": boq_line["unit"],
                "quoted_in_boq_unit": _r(qty_boq),
                "diff_pct": round(diff, 1),
                "status": "over"
                if diff > QUANTITY_TOLERANCE_PCT
                else "under"
                if diff < -QUANTITY_TOLERANCE_PCT
                else "ok",
            }

    if bench is None:
        return {
            **out,
            "status": "no_benchmark",
            "reason": f"no benchmark rate for {item} in {city}",
        }

    rate_b = _convert(rate_base, base, bench["unit"], bench["thickness_m"], rate=True)
    qty_b = _convert(qty_base, base, bench["unit"], bench["thickness_m"], rate=False)
    if rate_b is None or qty_b is None:
        return {
            **out,
            "status": "unit_mismatch",
            "reason": f"{line.unit} cannot be compared with the benchmark unit {bench['unit']}",
        }
    # How many quote units one benchmark unit is, to state the counter rate in the quote's unit.
    per_quote_unit = line.rate_inr / rate_b
    out["benchmark"] = {
        **{
            k: bench[k]
            for k in (
                "unit",
                "low_inr",
                "median_inr",
                "high_inr",
                "month",
                "source",
                "source_url",
                "spec",
            )
        },
        "rate_in_benchmark_unit": _r(rate_b),
        "median_in_quote_unit": _r(bench["median_inr"] * per_quote_unit),
    }
    if rate_b > bench["high_inr"]:
        gap_per_unit = rate_b - bench["high_inr"]
        return {
            **out,
            "status": "above_range",
            "reason": "rate is above the market range",
            "gap_inr_per_unit": _r(gap_per_unit),
            "gap_inr": _r(gap_per_unit * qty_b),
            "gap_pct": round(gap_per_unit / bench["high_inr"] * 100, 1),
            "over_median_inr": _r((rate_b - bench["median_inr"]) * qty_b),
        }
    status = "below_range" if rate_b < bench["low_inr"] else "within_range"
    return {**out, "status": status, "reason": ""}


def check_quote(
    quote: dict[str, Any],
    boq_lines: list[dict[str, Any]],
    city: str = "mumbai",
    seed: rates_mod.Seed | None = None,
) -> dict[str, Any]:
    """Check every line of a quote. ``quote`` is ``{quote_id?, vendor?, lines: [...]}``."""
    if not isinstance(quote, dict):
        raise BadQuote("quote must be an object")
    seed = seed or rates_mod.load_seed()
    lines = parse_lines(quote.get("lines"))
    boq = {line["item"]: line for line in boq_lines}
    checked = [check_line(line, boq, city, seed) for line in lines]
    flagged = [c for c in checked if c["status"] == "above_range"]
    quoted = sum(c["rate_inr"] * c["quantity"] for c in checked if c["status"] != "bad_line")
    return {
        "quote_id": quote.get("quote_id"),
        "vendor": quote.get("vendor"),
        "city": city,
        "lines": checked,
        "totals": {
            "quoted_inr": _r(quoted),
            "lines": len(checked),
            "above_range": len(flagged),
            "gap_inr": _r(sum(c["gap_inr"] for c in flagged)),
            "over_median_inr": _r(sum(c["over_median_inr"] for c in flagged)),
            "not_checked": sum(
                1
                for c in checked
                if c["status"]
                in {"no_match", "no_benchmark", "not_in_boq", "unit_mismatch", "bad_line"}
            ),
            "quantity_off": sum(
                1 for c in checked if c["quantity_check"] and c["quantity_check"]["status"] != "ok"
            ),
            "arithmetic_errors": sum(1 for c in checked if c["arithmetic_ok"] is False),
        },
        "notes": rates_mod.notes(seed),
    }
