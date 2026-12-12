"""Follow-up questions for missing facts (F1.3, S2.2; contract proposal CR-20).

Before designing, the brief is checked for the facts a layout needs. Anything missing becomes a
question from a fixed list, so the owner never sees model-written text and the wording is the
same every time. At most ``MAX_QUESTIONS`` are asked, once per brief: when the owner answers,
the answers are added to the brief and the design goes ahead even if some are still vague.

The check is plain pattern matching on English and common Indian phrasing ("30x40", "G+1",
"2BHK", "east facing"). It never calls a model, so it costs nothing and cannot be steered by
the brief. A brief it cannot read simply gets the questions.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

MAX_QUESTIONS = 5
MAX_ANSWER_CHARS = 200


@dataclass(frozen=True)
class Question:
    id: str
    text: str
    label: str  # how the answer is introduced when added to the brief


QUESTIONS: tuple[Question, ...] = (
    Question("plot_size", "What is the size of your plot? For example 30 x 40 ft.", "Plot size"),
    Question(
        "floors",
        "How many floors do you want? For example ground only, G+1 or G+2.",
        "Floors",
    ),
    Question("bedrooms", "How many bedrooms do you need?", "Bedrooms"),
    Question(
        "facing",
        "Which direction does the road side of the plot face: north, south, east or west?",
        "Plot facing",
    ),
    Question("parking", "Do you need parking for a car or two-wheeler inside the plot?", "Parking"),
)
QUESTION_IDS = frozenset(q.id for q in QUESTIONS)

_NUM = r"\d+(?:\.\d+)?"
_WORD_NUMS = r"one|two|three|four|five|single|double"
_PATTERNS: dict[str, re.Pattern[str]] = {
    "plot_size": re.compile(
        rf"\b{_NUM}\s*(?:(?:ft|feet|m|')\s*)?(?:x|\*|×|by)\s*{_NUM}(?!\d)"
        rf"|\b{_NUM}\s*(?:sq\.?\s*(?:ft|feet|m|yd|yards)|square\s+(?:feet|metres|meters|yards)|gaj|guntha|cents?)\b",
        re.IGNORECASE,
    ),
    "floors": re.compile(
        rf"\bg\s*\+\s*\d\b|\bground\s+(?:floor\s+)?only\b|\bduplex\b|\btriplex\b"
        rf"|\b(?:\d|{_WORD_NUMS})[\s-]*(?:floors?|stor(?:e)?ys?|storied)\b|\bsingle[\s-]*floor\b"
        rf"|\bbungalow\b",
        re.IGNORECASE,
    ),
    "bedrooms": re.compile(
        rf"\b\d\s*bhk\b|\b\d\s*rk\b|\b(?:\d|{_WORD_NUMS})\s*(?:bed(?:room)?s?|br)\b",
        re.IGNORECASE,
    ),
    "facing": re.compile(
        r"\b(?:north|south|east|west)(?:[\s-]*(?:east|west))?[\s-]*fac(?:ing|ed)\b"
        r"|\bfac(?:ing|es)\s+(?:the\s+)?(?:north|south|east|west)\b"
        r"|\broad\s+(?:on\s+(?:the\s+)?)?(?:north|south|east|west)\b",
        re.IGNORECASE,
    ),
    "parking": re.compile(
        r"\b(?:car|bike|two[\s-]*wheeler|scooter)?\s*(?:parking|garage|porch|car\s+shed|stilt)\b"
        r"|\bno\s+(?:car|parking)\b",
        re.IGNORECASE,
    ),
}


def known_facts(brief: str) -> set[str]:
    """Ids of the facts the brief already gives."""
    return {fid for fid, pattern in _PATTERNS.items() if pattern.search(brief or "")}


def questions_for(brief: str) -> list[Question]:
    """The fixed questions for facts the brief leaves out, at most MAX_QUESTIONS."""
    known = known_facts(brief)
    return [q for q in QUESTIONS if q.id not in known][:MAX_QUESTIONS]


_CONTROL = re.compile(r"[\s\x00-\x1f\x7f]+")  # \s also covers U+2028, U+2029 and U+0085


def brief_with_answers(brief: str, answers: dict[str, str]) -> str:
    """The brief with the owner's answers added, in the fixed question order.

    Unknown ids are ignored (the API refuses them first); answers are single-lined and capped.
    """
    lines = []
    for q in QUESTIONS:
        answer = answers.get(q.id)
        if answer is None:
            continue
        clean = _CONTROL.sub(" ", answer).strip()[:MAX_ANSWER_CHARS]
        if clean:
            lines.append(f"- {q.label}: {clean}")
    if not lines:
        return brief
    return f"{brief.rstrip()}\n\nOwner's answers to follow-up questions:\n" + "\n".join(lines)
