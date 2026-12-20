"""Clause-aware chunker for the rule sources listed in rag/sources.json.

Input is the text pdftotext makes from a source PDF, with a form feed between pages. Output is a
list of chunks, one dict each:

    {"id", "source", "source_title", "unit", "title", "clause", "clauses",
     "page", "page_end", "pdf_page", "text"}

- Regulations (DCPR 2034, parser "regulations"): a chunk stays inside one regulation and is
  labelled with every clause that starts in it, such as "37(2)(i)", plus any table, such as
  "Table 14".
- Guides (the Vastu guide, parser "guide"): a chunk stays inside one section and is labelled by
  paragraph, such as "Kitchen, para. 2", counted the way the compliance rules cite them.

Pages are the ones citations use: the printed page for DCPR, the PDF page for the guide.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

MAX_CHARS = 1500  # body text per chunk, before the one-line header

# --- pages ------------------------------------------------------------------------------------


def split_pages(text: str) -> list[str]:
    """pdftotext puts a form feed after every page."""
    pages = text.split("\f")
    if pages and not pages[-1].strip():
        pages.pop()
    return pages


@dataclass
class Line:
    page: int  # page used in citations
    pdf_page: int
    text: str


@dataclass
class Segment:
    """Text under one clause. Chunks are packed from segments and never cross a unit."""

    unit: str  # regulation number or section name
    title: str  # regulation title or section name
    clause: str
    labels: list[str] = field(default_factory=list)  # extra labels such as "Table 14"
    lines: list[Line] = field(default_factory=list)


# --- regulations (DCPR) -----------------------------------------------------------------------

_FOOTER_PAGE = re.compile(r"^\s*(\d{1,3})\s+Development Plan 2034\s*$")
_BOILERPLATE = [
    re.compile(p)
    for p in (
        r"^\s*DCPR-2034\s*$",
        r"Development Control and Promotion Regulation-2034",
        r"^\s*Municipal Corporation of Greater Mumbai\s*$",
        r"^\s*Development Plan 2034\s*$",
        r"^\s*PART\s*[-–]?\s*[IVXL]+\b",
    )
]
_REG_HEADING = re.compile(r"^\(?(\d{1,2})\)?(?:\s*\.\s*|\s+)((?:\(1\)\s*)?[A-Z].{2,})$")
_WORD = re.compile(r"[a-z0-9]+")
_MARKER_FORMS = r"[0-9]{1,3}|[ivxlcdm]{1,7}|[IVXLCDM]{1,7}|[a-zA-Z]"
# one or more markers at the start of a line, then words: "(3) Plinth", "(10)(a) Letter Box"
_MARKERS = re.compile(rf"^((?:\(\s*(?:{_MARKER_FORMS})\s*\)\.?\s*)+)(?=[A-Za-z\"“‘'])")
_ONE_MARKER = re.compile(rf"\(\s*({_MARKER_FORMS})\s*\)")
_TABLE = re.compile(r"^Table\s*No\.?\s*[:\-–]?\s*(\d{1,2}[A-Z]?)\b", re.IGNORECASE)
_MAX_REG_SKIP = 3  # a heading is taken as the next regulation only within this many numbers


def _roman(n: int) -> str:
    out = ""
    for value, digits in ((10, "x"), (9, "ix"), (5, "v"), (4, "iv"), (1, "i")):
        while n >= value:
            out += digits
            n -= value
    return out


_ROMAN = {_roman(i): i for i in range(1, 40)}


def _readings(token: str) -> list[tuple[str, int]]:
    """Ways to read a marker: ("n", 3) for (3), ("r", 2) for (ii), ("a", 2) for (b) ...

    Upper-case kinds are separate levels: "R" for (II), "A" for (B). A single letter that is
    also a roman numeral, such as (i) or (v), has both readings, roman first.
    """
    if token.isdigit():
        return [("n", int(token))]
    out: list[tuple[str, int]] = []
    low = token.lower()
    if low in _ROMAN:
        out.append(("r" if token.islower() else "R", _ROMAN[low]))
    if len(token) == 1:
        out.append(("a" if token.islower() else "A", ord(low) - ord("a") + 1))
    return out


class ClauseTracker:
    """Follows the open sub-clause levels of one regulation, e.g. (2) > (iv) > (c).

    A marker is taken only when it continues an open level ((iii) after (ii)) or opens a new
    level at its first value ((a) under (iv)). Anything else, such as a cross-reference at the
    start of a line or a column number in a table, is ignored.
    """

    def __init__(self) -> None:
        self.stack: list[tuple[str, int, str]] = []

    def reset(self) -> None:
        self.stack = []

    def feed(self, token: str) -> bool:
        readings = _readings(token)
        kinds = [k for k, _, _ in self.stack]
        for kind, value in readings:
            if kind in kinds:
                level = kinds.index(kind)
                if value == self.stack[level][1] + 1:
                    del self.stack[level:]
                    self.stack.append((kind, value, token))
                    return True
        for kind, value in readings:
            if kind not in kinds and value == 1:
                self.stack.append((kind, value, token))
                return True
        return False

    def path(self) -> str:
        return "".join(f"({token})" for _, _, token in self.stack)


def _feed_all(tracker: ClauseTracker, tokens: list[str]) -> bool:
    """Feed markers left to right; true when at least the first one was taken."""
    taken = False
    for token in tokens:
        if not tracker.feed(token):
            break
        taken = True
    return taken


def _clean_page(raw: str, pdf_page: int, page_offset: int) -> tuple[int, list[str]]:
    """Drop running headers and footers; return the printed page and the remaining lines."""
    printed = pdf_page - page_offset
    kept: list[str] = []
    for line in raw.splitlines():
        m = _FOOTER_PAGE.match(line)
        if m:
            printed = int(m[1])
            continue
        if any(p.search(line) for p in _BOILERPLATE):
            continue
        text = " ".join(line.split())
        if text:
            kept.append(text)
    return printed, kept


def _words(text: str) -> list[str]:
    """Lower-case words, plural "s" dropped, so "Heights of" matches "Height of"."""
    return [w[:-1] if len(w) > 3 and w.endswith("s") else w for w in _WORD.findall(text.lower())]


def _heading(line: str, reg: int, units: dict[str, str]) -> tuple[int, str, bool] | None:
    """(number, title, opens with (1)) when the line is the heading of a following regulation.

    The number must come within _MAX_REG_SKIP of the current one. With a title list from the
    source's index, the line must also start with the first two words of that title, which
    keeps numbered table rows and lists from being read as headings; a number the list leaves
    out is never a heading.
    """
    m = _REG_HEADING.match(line)
    if not m or not reg < int(m[1]) <= reg + _MAX_REG_SKIP:
        return None
    number, rest = int(m[1]), m[2]
    opens = rest.startswith("(1)")
    title = rest[3:].strip() if opens else rest.strip()
    known = units.get(str(number))
    if units and known is None:
        return None
    if known is not None:
        want = _words(known)[:2]
        if _words(title)[: len(want)] != want:
            return None
        title = known
    return number, title, opens


def parse_regulations(text: str, source: dict[str, Any]) -> list[Segment]:
    """Segments of a regulations document, each under one clause path such as 37(2)(i)."""
    first = source.get("first_pdf_page", 1)
    last = source.get("last_pdf_page")
    offset = source.get("page_offset", 0)
    units: dict[str, str] = source.get("units", {})
    segments: list[Segment] = []
    tracker = ClauseTracker()
    reg, title = 0, ""
    current: Segment | None = None

    def start(clause: str, labels: list[str] | None = None) -> Segment:
        seg = Segment(unit=str(reg), title=title, clause=clause, labels=labels or [])
        segments.append(seg)
        return seg

    for pdf_page, raw in enumerate(split_pages(text), start=1):
        if pdf_page < first or (last is not None and pdf_page > last):
            continue
        printed, lines = _clean_page(raw, pdf_page, offset)
        for line in lines:
            heading = _heading(line, reg, units)
            if heading:
                reg, title, opens = heading
                tracker.reset()
                if opens:  # "17 (1) Development of ..." opens its first sub-clause too
                    tracker.feed("1")
                current = start(f"{reg}{tracker.path()}")
            elif current is None:
                continue  # before the first regulation
            else:
                markers = _MARKERS.match(line)
                table = _TABLE.match(line)
                if markers and _feed_all(tracker, _ONE_MARKER.findall(markers[1])):
                    current = start(f"{reg}{tracker.path()}")
                elif table:
                    current = start(current.clause, [f"Table {table[1]}"])
            current.lines.append(Line(printed, pdf_page, line))
    return [s for s in segments if s.lines]


# --- guides (Vastu) ---------------------------------------------------------------------------

_SENTENCE_END = (".", "?", "!", '"', "”", "’")
_SHORT_LINE = 70  # a line ending a sentence and shorter than this ends its paragraph
_HEADING_MAX_CHARS = 45
_HEADING_MAX_WORDS = 7


def _is_heading(line: str) -> bool:
    return (
        len(line) <= _HEADING_MAX_CHARS
        and len(line.split()) <= _HEADING_MAX_WORDS
        and line[:1].isupper()
        and not line.endswith((*_SENTENCE_END, ",", ";", ":"))
    )


def _inline_heading(line: str, following: list[str]) -> bool:
    """A heading printed with no blank line around it: a heading-like line before a capital."""
    return bool(following) and following[0][:1].isupper() and _is_heading(line)


def _paragraphs(text: str, source: dict[str, Any]) -> list[list[tuple[int, str]]]:
    """(pdf page, line) pairs per paragraph. A paragraph cut by a page break is joined back up."""
    first = source.get("first_pdf_page", 1)
    last = source.get("last_pdf_page")
    out: list[list[tuple[int, str]]] = []
    for pdf_page, raw in enumerate(split_pages(text), start=1):
        if pdf_page < first or (last is not None and pdf_page > last):
            continue
        lines = [" ".join(raw_line.split()) for raw_line in raw.splitlines()]
        blocks: list[list[str]] = [[]]
        for n, line in enumerate(lines):
            block = blocks[-1]
            ends = block and block[-1].endswith(_SENTENCE_END) and len(block[-1]) < _SHORT_LINE
            if not line or ends or _inline_heading(line, lines[n + 1 : n + 2]):
                if block:
                    blocks.append([])
                if not line:
                    continue
            blocks[-1].append(line)
        for i, block in enumerate(b for b in blocks if b):
            paragraph = [(pdf_page, line) for line in block]
            if i == 0 and out and block[0][:1].islower():
                out[-1].extend(paragraph)  # continues the last paragraph of the page before
            else:
                out.append(paragraph)
    return out


def parse_guide(text: str, source: dict[str, Any]) -> list[Segment]:
    """One segment per paragraph, labelled "<section>, para. <n>"."""
    segments: list[Segment] = []
    section, number = "Introduction", 0
    for lines in _paragraphs(text, source):
        if _is_heading(lines[0][1]):
            section, number = lines[0][1], 0
            lines = lines[1:]
            if not lines:
                continue
        number += 1
        seg = Segment(unit=section, title=section, clause=f"{section}, para. {number}")
        seg.lines = [Line(pdf_page, pdf_page, line) for pdf_page, line in lines]
        segments.append(seg)
    return segments


# --- packing ----------------------------------------------------------------------------------

PARSERS = {"regulations": parse_regulations, "guide": parse_guide}


def _pieces(seg: Segment, max_chars: int) -> Iterable[Segment]:
    """Split a segment longer than max_chars at line breaks; each piece keeps its labels."""
    piece = Segment(seg.unit, seg.title, seg.clause, list(seg.labels))
    size = 0
    for line in seg.lines:
        if piece.lines and size + len(line.text) + 1 > max_chars:
            yield piece
            piece = Segment(seg.unit, seg.title, seg.clause, list(seg.labels))
            size = 0
        piece.lines.append(line)
        size += len(line.text) + 1
    if piece.lines:
        yield piece


def _header(source: dict[str, Any], group: list[Segment], labels: list[str], page: int) -> str:
    unit = group[0]
    if source["parser"] == "regulations":
        where = f"Regulation {unit.unit} ({unit.title})"
    else:
        where = f"Section {unit.unit}"
    return f"{source['short']} | {where} | {'; '.join(labels)} | page {page}"


def pack(segments: list[Segment], source: dict[str, Any], max_chars: int = MAX_CHARS) -> list[dict]:
    """Greedily fill chunks with whole segments of the same unit, up to max_chars."""
    chunks: list[dict] = []
    group: list[Segment] = []
    size = 0

    def flush() -> None:
        nonlocal group, size
        if not group:
            return
        labels: list[str] = []
        for seg in group:
            for label in (seg.clause, *seg.labels):
                if label not in labels:
                    labels.append(label)
        lines = [line for seg in group for line in seg.lines]
        body = "\n".join(line.text for line in lines)
        chunks.append(
            {
                "id": f"{source['id']}-{len(chunks) + 1:04d}",
                "source": source["id"],
                "source_title": source["short"],
                "unit": group[0].unit,
                "title": group[0].title,
                "clause": labels[0],
                "clauses": labels,
                "page": lines[0].page,
                "page_end": lines[-1].page,
                "pdf_page": lines[0].pdf_page,
                "text": _header(source, group, labels, lines[0].page) + "\n" + body,
            }
        )
        group, size = [], 0

    for seg in segments:
        for piece in _pieces(seg, max_chars):
            length = sum(len(line.text) + 1 for line in piece.lines)
            if group and (piece.unit != group[0].unit or size + length > max_chars):
                flush()
            group.append(piece)
            size += length
    flush()
    return chunks


def chunk_text(text: str, source: dict[str, Any], max_chars: int = MAX_CHARS) -> list[dict]:
    """Chunks of one source's text, using the parser its manifest entry names."""
    parser = PARSERS.get(source.get("parser", ""))
    if parser is None:
        raise ValueError(f"source {source.get('id')!r}: unknown parser {source.get('parser')!r}")
    return pack(parser(text, source), source, max_chars)
