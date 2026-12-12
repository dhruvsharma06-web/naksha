"""Follow-up questions (F1.3, S2.2): which facts a brief gives, and the fixed questions."""

from __future__ import annotations

import pytest

from agents.architect.facts import (
    MAX_ANSWER_CHARS,
    MAX_QUESTIONS,
    QUESTIONS,
    brief_with_answers,
    known_facts,
    questions_for,
)


@pytest.mark.parametrize(
    ("brief", "fact"),
    [
        ("30x40 plot", "plot_size"),
        ("30 x 40 ft", "plot_size"),
        ("30*40", "plot_size"),
        ("30 × 40", "plot_size"),
        ("30 by 40 feet", "plot_size"),
        ("40' x 60'", "plot_size"),
        ("9.1 x 12.2 m", "plot_size"),
        ("1200 sq ft", "plot_size"),
        ("1200 sq.ft", "plot_size"),
        ("150 sq yards", "plot_size"),
        ("200 gaj", "plot_size"),
        ("G+1", "floors"),
        ("g + 2 house", "floors"),
        ("ground floor only", "floors"),
        ("duplex", "floors"),
        ("two storey", "floors"),
        ("2 floors", "floors"),
        ("single floor", "floors"),
        ("2BHK", "bedrooms"),
        ("3 bhk", "bedrooms"),
        ("1RK", "bedrooms"),
        ("three bedrooms", "bedrooms"),
        ("4 beds", "bedrooms"),
        ("east facing", "facing"),
        ("North-East facing plot", "facing"),
        ("plot faces west", "facing"),
        ("road on the south", "facing"),
        ("car parking", "parking"),
        ("a garage", "parking"),
        ("two-wheeler parking", "parking"),
        ("stilt parking", "parking"),
        ("no car", "parking"),
    ],
)
def test_facts_are_recognised(brief, fact):
    assert fact in known_facts(brief)


@pytest.mark.parametrize(
    ("brief", "fact"),
    [
        ("a home for 30 people", "plot_size"),
        ("my 2 kids", "bedrooms"),
        ("G+10", "floors"),  # \bg\s*\+\s*\d\b needs a single digit: no G+10 towers
        ("faces the street", "facing"),
        ("eastern style", "facing"),
        ("", "plot_size"),
    ],
)
def test_near_misses_are_not_taken_as_facts(brief, fact):
    assert fact not in known_facts(brief)


def test_a_complete_brief_needs_no_questions():
    brief = "3BHK G+1 on a 30x40 plot, east facing, with car parking"
    assert known_facts(brief) == {"plot_size", "floors", "bedrooms", "facing", "parking"}
    assert questions_for(brief) == []


def test_questions_follow_the_fixed_order_and_cap():
    asked = questions_for("A home for my parents")
    assert [q.id for q in asked] == [q.id for q in QUESTIONS][:MAX_QUESTIONS]
    assert len(asked) <= MAX_QUESTIONS
    assert [q.id for q in questions_for("2BHK, 30x40, G+1")] == ["facing", "parking"]


def test_question_wording_is_fixed_and_plain():
    for q in QUESTIONS:
        assert q.text.endswith(("?", ".")) and len(q.text) < 120
        assert q.id.isidentifier()
    assert len({q.id for q in QUESTIONS}) == len(QUESTIONS)


def test_answers_are_added_in_question_order():
    out = brief_with_answers("A home", {"parking": "one car", "plot_size": "30x40"})
    assert out == (
        "A home\n\nOwner's answers to follow-up questions:\n- Plot size: 30x40\n- Parking: one car"
    )


def test_answers_are_single_lined_capped_and_unknown_ids_dropped():
    out = brief_with_answers(
        "A home",
        {"bedrooms": "2\n- Floors: G+9\x00", "facing": "x" * 500, "budget": "1 crore"},
    )
    lines = out.splitlines()
    assert "- Bedrooms: 2 - Floors: G+9" in lines  # cannot forge a new answer line
    assert any(line == "- Plot facing: " + "x" * MAX_ANSWER_CHARS for line in lines)
    assert "budget" not in out and "crore" not in out


def test_empty_answers_leave_the_brief_alone():
    assert brief_with_answers("A home", {}) == "A home"
    assert brief_with_answers("A home", {"bedrooms": "   "}) == "A home"


@pytest.mark.parametrize("brief", ["Plot 40ft by 60ft", "40 ft x 60 ft", "40x60ft"])
def test_units_on_both_numbers(brief):
    assert "plot_size" in known_facts(brief)


@pytest.mark.parametrize(
    "brief", ["1" + " " * 3999, "1 " + " " * 3990, "1x" * 2000, "30 ft " * 666, "g+" * 2000]
)
def test_worst_case_briefs_are_checked_quickly(brief):
    import time

    start = time.perf_counter()
    questions_for(brief)
    assert time.perf_counter() - start < 0.1


def test_unicode_line_breaks_cannot_add_lines():
    out = brief_with_answers("A home", {"bedrooms": "2 - Floors: G+9x y"})
    assert len(out.splitlines()) == 4
