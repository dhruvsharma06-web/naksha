"""Rule data tests: every rule is cited, every limit is in the words it quotes, and no rule is
unused. The limits are pinned to the values read from the sources (page numbers in the files)."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from agents.compliance import checks, rules
from agents.compliance.rules import RULES, RuleError, cite, load_rules

GOOD_SOURCE = {
    "id": "s",
    "short": "S",
    "title": "Source",
    "publisher": "P",
    "url": "https://example.org/s.pdf",
    "retrieved": "2026-12-12",
    "sha256": "0" * 64,
    "pages": "printed",
}


def write(tmp_path: Path, name: str, rule: dict, source: dict | None = None) -> Path:
    data = {"source": source or GOOD_SOURCE, "rules": [rule]}
    (tmp_path / name).write_text(json.dumps(data), encoding="utf-8")
    return tmp_path


GOOD_RULE = {
    "id": "r1",
    "clause": "Reg 1",
    "page": 3,
    "quote": "A door shall be at least 0.9 m wide.",
    "limits": {"w": {"value": 0.9, "as_written": "0.9 m"}},
}


def test_every_rule_has_a_full_citation():
    assert RULES
    for rule in RULES.values():
        assert rule.clause and rule.page >= 1 and len(rule.quote) >= 20
        assert rule.citation == f"{rule.clause}, p. {rule.page}"
        src = rule.source
        assert src.url.startswith("https://")
        assert re.fullmatch(r"[0-9a-f]{64}", src.sha256)
        assert src.title and src.publisher and src.retrieved and src.pages
        for limit in rule.limits.values():
            assert limit.as_written in rule.quote


def test_every_rule_is_used_by_the_checks():
    source = Path(checks.__file__).read_text(encoding="utf-8")
    unused = [rule_id for rule_id in RULES if f'"{rule_id}"' not in source]
    assert unused == []


DCPR_LIMITS = {
    "dcpr-37-2-t14-habitable-width": {"min_width_m": 2.4},
    "dcpr-37-2-t14-kitchen-width": {"min_width_m": 1.8},
    "dcpr-37-2-t14-kitchen-width-one-room": {"min_width_m": 2.1},
    "dcpr-37-2-t14-bathroom": {"min_area_m2": 1.5, "min_width_m": 1.1},
    "dcpr-37-2-t14-wc": {"min_area_m2": 1.1, "min_width_m": 0.9},
    "dcpr-37-2-t14-bath-wc": {"min_area_m2": 2.2, "min_width_m": 1.1},
    "dcpr-37-2-iv-c-kitchen-window": {"min_window_area_m2": 1.0},
    "dcpr-37-3-ii-a-bath-wc-ventilation": {"min_opening_area_m2": 0.3, "min_opening_width_m": 0.3},
    "dcpr-37-3-ii-b-wc-over-kitchen": {},
    "dcpr-37-14-i-door-width": {"min_width_m": 0.9, "min_width_bath_wc_store_m": 0.7},
    "dcpr-37-14-ii-door-height": {"min_height_m": 2.0},
    "dcpr-37-15-t16-internal-stair-width": {"min_width_m": 0.9},
    "dcpr-40-1-a-habitable-light": {"floor_area_divisor": 6},
    "dcpr-40-1-b-min-opening": {
        "habitable_min_area_m2": 1.0,
        "store_min_area_m2": 0.3,
        "store_min_dimension_m": 0.3,
    },
}


def test_dcpr_limits_are_the_values_read_from_the_source():
    dcpr = {rid: r for rid, r in RULES.items() if r.source.id == "dcpr-2034"}
    assert set(dcpr) == set(DCPR_LIMITS)
    for rid, expected in DCPR_LIMITS.items():
        assert {k: v.value for k, v in dcpr[rid].limits.items()} == expected


def test_vastu_rules_are_never_blocking():
    findings = [f for name in ("plan_2bhk.json", "plan_g1_villa.json") for f in _fixture(name)]
    vastu = [f for f in findings if f["rule_source"].startswith("Complete Vastu Guide")]
    assert vastu and all(f["severity"] != "blocking" for f in vastu)


def _fixture(name: str) -> list[dict]:
    path = Path(__file__).resolve().parents[3] / "fixtures" / name
    return checks.check(json.loads(path.read_text(encoding="utf-8")))


def test_loader_accepts_a_good_file(tmp_path):
    loaded = load_rules(write(tmp_path, "a.json", GOOD_RULE))
    assert loaded["r1"].limit("w") == 0.9


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"clause": ""}, "'clause' must be a non-empty string"),
        ({"quote": " "}, "'quote' must be a non-empty string"),
        ({"page": 0}, "'page' must be a positive whole number"),
        ({"page": "3"}, "'page' must be a positive whole number"),
        ({"limits": {"w": {"value": 1.2, "as_written": "1.2 m"}}}, "is not in the quote"),
        ({"zones": {"warn": ["UP"]}}, "zones must be"),
    ],
)
def test_loader_refuses_a_rule_without_its_citation(tmp_path, change, message):
    with pytest.raises(RuleError, match=re.escape(message)):
        load_rules(write(tmp_path, "a.json", {**GOOD_RULE, **change}))


def test_loader_refuses_a_source_without_a_url_and_duplicate_ids(tmp_path):
    with pytest.raises(RuleError, match="'url'"):
        load_rules(write(tmp_path, "a.json", GOOD_RULE, {**GOOD_SOURCE, "url": ""}))
    write(tmp_path, "a.json", GOOD_RULE)
    write(tmp_path, "b.json", GOOD_RULE)
    with pytest.raises(RuleError, match="used twice"):
        load_rules(tmp_path)


def test_cite_is_the_only_way_to_a_finding():
    f = cite("dcpr-37-14-i-door-width", "blocking", " Door too narrow. ", ["d", "r", "d"])
    assert f == {
        "rule_source": "DCPR 2034 (Greater Mumbai)",
        "clause": "Regulation 37(14)(i), p. 229",
        "severity": "blocking",
        "message": "Door too narrow.",
        "element_ids": ["d", "r"],
    }
    with pytest.raises(KeyError):
        cite("made-up-rule", "info", "m", [])
    with pytest.raises(ValueError):
        cite("dcpr-37-14-i-door-width", "fatal", "m", [])
    with pytest.raises(ValueError):
        cite("dcpr-37-14-i-door-width", "info", "  ", [])


def test_sources_are_listed_once_each():
    assert [s.id for s in rules.sources()] == ["dcpr-2034", "vastu-complete-guide"]
