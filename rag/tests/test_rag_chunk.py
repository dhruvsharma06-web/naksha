"""Chunker tests on small synthetic texts shaped like the pdftotext output of the real sources."""

from rag.chunk import ClauseTracker, _heading, chunk_text, parse_guide, parse_regulations

REGS = {
    "id": "toy_regs",
    "short": "Toy Regs",
    "parser": "regulations",
    "first_pdf_page": 2,
    "page_offset": 1,
    "units": {
        "1": "Short Title and Commencement",
        "2": "Requirements of parts of buildings",
        "3": "Applicability",
    },
}

INDEX_PAGE = "INDEX\n1. Short Title and Commencement ........ 1\n"
PAGE_A = """DCPR-2034
PART – VIII GENERAL BUILDING REQUIREMENTS
1. Short Title and Commencement
(1) These regulations shall be called the toy regulations.
(2) They come into force on the date of notification.
2 Requirements of parts of buildings
(1) Plinth-
(i) Main building- The plinth shall not be less than 30 cm.
(ii) Interior courtyards shall be raised at least 15 cm.
(2) Size of rooms-
Table No: 14
Serial Occupancy Minimum width
(1) (2) (3)
1 Any habitable room 2.4
3. Kitchen in a two-room tenement 1.8
Development Control and Promotion Regulation-2034
      12        Development Plan 2034
Municipal Corporation of Greater Mumbai
"""
PAGE_B = """DCPR-2034
(3) Doors-
(4)(a) Letter Box Room: a letter box room shall be provided.
(b) Letter boxes shall be provided for every unit.
(5) Stairs- No flight shall contain more than 12 risers.
(ii) a cross-reference at the start of a line that is not the next clause
3. Applicability
These rules apply to all buildings in the toy city.
      13        Development Plan 2034
"""
TOY_TEXT = "\f".join([INDEX_PAGE, PAGE_A, PAGE_B]) + "\f"


def _segments():
    return parse_regulations(TOY_TEXT, REGS)


def _clauses():
    return [s.clause for s in _segments()]


def test_regulation_headings_and_clause_paths():
    assert _clauses() == [
        "1",  # the heading line
        "1(1)",
        "1(2)",
        "2",
        "2(1)",
        "2(1)(i)",
        "2(1)(ii)",
        "2(2)",
        "2(2)",  # the table keeps its clause and adds a label
        "2(3)",
        "2(4)(a)",
        "2(4)(b)",
        "2(5)",
        "3",
    ]


def test_index_page_before_first_pdf_page_is_skipped():
    text = " ".join(line.text for s in _segments() for line in s.lines)
    assert "INDEX" not in text


def test_printed_page_comes_from_the_footer():
    by_clause = {s.clause: s for s in _segments()}
    assert by_clause["2(1)(i)"].lines[0].page == 12
    assert by_clause["2(1)(i)"].lines[0].pdf_page == 2
    assert by_clause["2(4)(a)"].lines[0].page == 13


def test_running_headers_and_footers_are_dropped():
    text = "\n".join(line.text for s in _segments() for line in s.lines)
    for boilerplate in ("DCPR-2034", "Municipal Corporation", "Development Plan 2034", "PART"):
        assert boilerplate not in text


def test_marker_run_opens_each_level():
    # "(4)(a)" must take (4) and then open (a) under it; "(b)" continues, "(5)" closes (a).
    assert "2(4)(a)" in _clauses()
    assert "2(4)(b)" in _clauses()
    assert "2(5)" in _clauses()


def test_table_label_and_column_numbers():
    table = [s for s in _segments() if s.labels == ["Table 14"]]
    assert len(table) == 1
    assert table[0].clause == "2(2)"
    lines = [line.text for line in table[0].lines]
    assert "(1) (2) (3)" in lines  # column numbers are text, not clauses
    assert "2(2)(1)" not in _clauses()


def test_numbered_table_row_is_not_a_regulation_heading():
    # "3. Kitchen ..." is a table row: its words do not match the index title of regulation 3.
    rows = [s for s in _segments() if any(line.text.startswith("3. Kitchen") for line in s.lines)]
    assert rows[0].unit == "2"


def test_out_of_sequence_marker_is_text():
    assert not any(c.endswith("(ii)") and c.startswith("2(5)") for c in _clauses())
    stairs = next(s for s in _segments() if s.clause == "2(5)")
    assert any("cross-reference" in line.text for line in stairs.lines)


def test_chunks_never_cross_a_regulation():
    chunks = chunk_text(TOY_TEXT, REGS, max_chars=10_000)
    assert [c["unit"] for c in chunks] == ["1", "2", "3"]
    for chunk in chunks:
        assert all(
            label.startswith(chunk["unit"]) or label.startswith("Table")
            for label in chunk["clauses"]
        )


def test_chunk_fields_and_header():
    chunk = chunk_text(TOY_TEXT, REGS, max_chars=10_000)[1]
    assert chunk["id"] == "toy_regs-0002"
    assert chunk["source"] == "toy_regs"
    assert chunk["clause"] == "2"
    assert "Table 14" in chunk["clauses"] and "2(1)(i)" in chunk["clauses"]
    assert (chunk["page"], chunk["page_end"], chunk["pdf_page"]) == (12, 13, 2)
    header = chunk["text"].split("\n", 1)[0]
    assert header.startswith("Toy Regs | Regulation 2 (Requirements of parts of buildings) | 2;")
    assert header.endswith("| page 12")


def test_long_segment_is_split_at_lines_and_keeps_its_label():
    body = "(1) Rule - the text of a long clause goes on.\n"
    body += "\n".join(f"line {n} of a long clause with plenty of words" for n in range(40))
    text = "\f" + "1. Short Title and Commencement\n" + body + "\n"
    chunks = chunk_text(text, REGS, max_chars=300)
    assert len(chunks) > 3
    assert chunks[0]["clauses"][0] == "1"  # the heading line
    for chunk in chunks[1:]:
        assert chunk["clauses"] == ["1(1)"]
    for chunk in chunks:
        assert len(chunk["text"].split("\n", 1)[1]) <= 300


def test_roman_and_letter_markers():
    t = ClauseTracker()
    assert t.feed("1") and t.feed("i") and t.feed("ii") and t.feed("a") and t.feed("b")
    assert t.path() == "(1)(ii)(b)"
    assert t.feed("iii")  # back up to the roman level
    assert t.path() == "(1)(iii)"
    assert not t.feed("v")  # (v) neither continues (iii) nor opens a level at 1

    letters = ClauseTracker()
    for token in "abcdefgh":
        assert letters.feed(token)
    assert letters.feed("i")  # after (h), (i) is the letter i
    assert letters.path() == "(i)"
    assert letters.stack[-1][:2] == ("a", 9)


def test_heading_matching_rules():
    assert _heading("43 Height of Buildings", 42, {"43": "Heights of Buildings"}) == (
        43,
        "Heights of Buildings",
        False,
    )
    assert _heading("47.Fire Protection Requirements", 46, {"47": "Fire Protection Requirements"})
    assert _heading(
        "(38) Special Design Requirement For", 37, {"38": "Special Design Requirement For"}
    )
    assert _heading("17 (1) Development of land", 16, {"17": "Development of land"}) == (
        17,
        "Development of land",
        True,
    )
    assert _heading("11. Recreation Ground", 10, {"11": "Land Reservation"}) is None
    assert _heading("9 Too far ahead", 2, {}) is None  # more than 3 numbers ahead
    assert _heading("(5) Stairs- no flight", 2, {"3": "Applicability"}) is None  # not in the index
    assert _heading("5 Stairs", 4, {}) == (5, "Stairs", False)  # no index: the number decides


GUIDE = {"id": "toy_guide", "short": "Toy Guide", "parser": "guide"}
GUIDE_TEXT = (
    "Toy Vastu Guide\n\n"
    "This guide collects traditional advice about building a house in a good way.\n\n"
    "Kitchen\n"
    "The kitchen should ideally be in the southeast corner of the house.\n\n"
    "The kitchen should not be next to or across from a toilet.\n"
    "Bedrooms\n"
    "The main bedroom should be on the southwest side of the house, and the children's\n"
    "\f"
    "bedrooms should be in the northwest or west.\n\n"
    "Stairways\n\n"
    "Best to build stairways on the southwest.\n"
    "\f"
)


def test_guide_paragraph_labels_and_pages():
    segments = parse_guide(GUIDE_TEXT, GUIDE)
    assert [s.clause for s in segments] == [
        "Toy Vastu Guide, para. 1",
        "Kitchen, para. 1",
        "Kitchen, para. 2",
        "Bedrooms, para. 1",
        "Stairways, para. 1",
    ]
    bedrooms = segments[3]
    assert bedrooms.lines[0].page == 1
    assert bedrooms.lines[-1].page == 2  # the paragraph cut by the page break is joined back up
    assert segments[4].lines[0].page == 2


def test_guide_chunks_stay_in_one_section():
    chunks = chunk_text(GUIDE_TEXT, GUIDE, max_chars=10_000)
    assert [c["unit"] for c in chunks] == ["Toy Vastu Guide", "Kitchen", "Bedrooms", "Stairways"]
    assert chunks[1]["clauses"] == ["Kitchen, para. 1", "Kitchen, para. 2"]
    assert chunks[1]["text"].startswith("Toy Guide | Section Kitchen | Kitchen, para. 1;")
