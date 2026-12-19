"""Tests for agents/cost/textract.py and document quotes in the cost agent.

No AWS calls. The Textract responses are built by ``textract_response`` below in the block shape
the Textract API documents (TABLE -> CELL -> WORD). They are sample data for the tests, not the
output of a real document.
"""

from __future__ import annotations

import itertools
import json
from pathlib import Path

import pytest

from agents.cost import agent as cost_agent
from agents.cost import textract
from agents.cost.quotes import lines_from_textract

FIXTURES = Path(__file__).resolve().parents[3] / "fixtures"
PLAN = json.loads((FIXTURES / "plan_2bhk.json").read_text(encoding="utf-8"))

HEADER = ["Sr. No.", "Description of work", "Unit", "Qty", "Rate (Rs)", "Amount (Rs)"]
ROWS_PAGE_1 = [
    HEADER,
    ["1", "230 mm brick masonry in CM 1:6, superstructure", "cum", "21.6", "7200", "155520"],
    ["", "Plaster work", "", "", "", ""],  # a sub-heading: skipped
    ["2", "12 mm cement plaster 1:4 on walls", "sqm", "180", "380", "68400"],
]
ROWS_PAGE_2 = [  # the same table carried on to page 2, without its header
    ["3", "Vitrified tile flooring 600 x 600", "sqm", "78", "1450", "113100"],
    ["", "Total", "", "", "", "337020"],  # a total: skipped (no rate)
]


_IDS = itertools.count()


def textract_response(*tables: list[list[str]], merged: bool = False) -> dict:
    """Blocks for the given tables, one table per page, in Textract's documented shape."""
    ids = (f"b{n}" for n in _IDS)  # unique across calls, like real Textract block ids
    blocks: list[dict] = []
    for page, rows in enumerate(tables, start=1):
        table = {"Id": next(ids), "BlockType": "TABLE", "Page": page, "Relationships": []}
        cell_ids = []
        for r, row in enumerate(rows, start=1):
            for c, text in enumerate(row, start=1):
                if merged and r == 1 and c == 2:
                    continue  # a cell Textract did not detect: read as empty
                cell = {"Id": next(ids), "BlockType": "CELL", "RowIndex": r, "ColumnIndex": c}
                words = [{"Id": next(ids), "BlockType": "WORD", "Text": w} for w in text.split()]
                if words:
                    cell["Relationships"] = [{"Type": "CHILD", "Ids": [w["Id"] for w in words]}]
                blocks += [cell, *words]
                cell_ids.append(cell["Id"])
        table["Relationships"] = [{"Type": "CHILD", "Ids": cell_ids}]
        blocks.append(table)
    return {"Blocks": blocks, "DocumentMetadata": {"Pages": len(tables)}}


class FakeTextract:
    """Records calls and returns queued responses."""

    def __init__(self, analyze=None, job_pages=None, error=None, start_error=None):
        self.analyze = analyze
        self.job_pages = list(job_pages or [])
        self.error = error
        self.start_error = start_error
        self.calls: list[tuple[str, dict]] = []

    def analyze_document(self, **kwargs):
        self.calls.append(("analyze_document", kwargs))
        if self.error:
            raise self.error
        return self.analyze

    def start_document_analysis(self, **kwargs):
        self.calls.append(("start_document_analysis", kwargs))
        if self.start_error:
            raise self.start_error
        return {"JobId": "job-1"}

    def get_document_analysis(self, **kwargs):
        self.calls.append(("get_document_analysis", kwargs))
        return self.job_pages.pop(0)


class FakeClientError(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.response = {"Error": {"Code": code}}


def test_continuation_table_reuses_the_header_and_numbers_lines_in_order():
    lines = lines_from_textract(textract_response(ROWS_PAGE_1, ROWS_PAGE_2))
    assert [(x["line_no"], x["description"], x["rate_inr"]) for x in lines] == [
        (1, "230 mm brick masonry in CM 1:6, superstructure", "7200"),
        (2, "12 mm cement plaster 1:4 on walls", "380"),
        (3, "Vitrified tile flooring 600 x 600", "1450"),
    ]


def test_table_without_a_header_and_no_earlier_table_is_ignored():
    assert lines_from_textract(textract_response(ROWS_PAGE_2)) == []


def test_a_continuation_with_a_different_width_is_not_guessed():
    narrow = [row[:4] for row in ROWS_PAGE_2]
    lines = lines_from_textract(textract_response(ROWS_PAGE_1, narrow))
    assert len(lines) == 2


def test_image_is_read_with_the_synchronous_call():
    client = FakeTextract(analyze=textract_response(ROWS_PAGE_1))
    out = textract.read_quote_document("quotes-bucket", "p1/quote.JPG", client)
    assert client.calls == [
        (
            "analyze_document",
            {
                "Document": {"S3Object": {"Bucket": "quotes-bucket", "Name": "p1/quote.JPG"}},
                "FeatureTypes": ["TABLES"],
            },
        )
    ]
    assert out["pages"] == 1 and out["partial"] is False
    assert len(out["lines"]) == 2


def test_pdf_waits_for_the_job_and_merges_paged_results():
    first, second = textract_response(ROWS_PAGE_1), textract_response(ROWS_PAGE_2)
    pages = [
        {"JobStatus": "IN_PROGRESS"},
        {**first, "JobStatus": "SUCCEEDED", "NextToken": "t2", "DocumentMetadata": {"Pages": 2}},
        {"JobStatus": "SUCCEEDED", "DocumentMetadata": {"Pages": 2}, "Blocks": second["Blocks"]},
    ]
    client = FakeTextract(job_pages=pages)
    slept: list[float] = []
    out = textract.read_quote_document("b", "q.pdf", client, sleep=slept.append)
    assert slept == [textract.POLL_SECONDS]
    assert [c[0] for c in client.calls] == [
        "start_document_analysis",
        "get_document_analysis",
        "get_document_analysis",
        "get_document_analysis",
    ]
    assert client.calls[3][1] == {"JobId": "job-1", "NextToken": "t2"}
    assert out["pages"] == 2
    assert [x["line_no"] for x in out["lines"]] == [1, 2, 3]


def test_partial_success_is_reported():
    pages = [{"JobStatus": "PARTIAL_SUCCESS", **textract_response(ROWS_PAGE_1)}]
    out = textract.read_quote_document(
        "b", "q.pdf", FakeTextract(job_pages=pages), sleep=lambda s: None
    )
    assert out["partial"] is True


def test_failed_job_is_not_retryable():
    pages = [{"JobStatus": "FAILED", "StatusMessage": "unsupported document"}]
    with pytest.raises(textract.QuoteReadError) as info:
        textract.read_quote_document("b", "q.pdf", FakeTextract(job_pages=pages))
    assert info.value.code == "document_unreadable"
    assert "unsupported document" in str(info.value)
    assert info.value.retryable is False


def test_slow_job_times_out_as_retryable():
    client = FakeTextract(job_pages=[{"JobStatus": "IN_PROGRESS"}] * 10)
    with pytest.raises(textract.QuoteReadError) as info:
        textract.read_quote_document("b", "q.pdf", client, sleep=lambda s: None, max_wait=4)
    assert info.value.code == "job_timeout" and info.value.retryable is True


def test_too_many_pages_is_refused():
    pages = [{"JobStatus": "SUCCEEDED", "DocumentMetadata": {"Pages": 51}, "Blocks": []}]
    with pytest.raises(textract.QuoteReadError, match="more than 50 pages"):
        textract.read_quote_document("b", "q.pdf", FakeTextract(job_pages=pages))


def test_document_with_no_quote_table_is_an_error_not_an_empty_quote():
    no_table = textract_response([["Dear Sir,", "please find our rates"]])
    with pytest.raises(textract.QuoteReadError) as info:
        textract.read_quote_document("b", "letter.png", FakeTextract(analyze=no_table))
    assert info.value.code == "no_quote_table"


def test_missing_header_cell_means_no_table_is_found():
    response = textract_response(ROWS_PAGE_1, merged=True)  # the Description header is lost
    with pytest.raises(textract.QuoteReadError, match="no table"):
        textract.read_quote_document("b", "q.png", FakeTextract(analyze=response))


@pytest.mark.parametrize(
    ("bucket", "key"),
    [("", "q.pdf"), ("b", ""), ("b", "quote.docx"), ("b", "x" * 1025 + ".pdf"), (None, "q.pdf")],
)
def test_bad_locations_are_refused_before_any_call(bucket, key):
    client = FakeTextract()
    with pytest.raises(textract.QuoteReadError) as info:
        textract.read_quote_document(bucket, key, client)
    assert info.value.code == "bad_document"
    assert client.calls == []


@pytest.mark.parametrize(
    ("code", "retryable"),
    [
        ("ThrottlingException", True),
        ("AccessDeniedException", False),
        ("InvalidS3ObjectException", False),
    ],
)
def test_aws_errors_keep_their_code(code, retryable):
    with pytest.raises(textract.QuoteReadError) as info:
        textract.read_quote_document("b", "q.png", FakeTextract(error=FakeClientError(code)))
    assert (info.value.code, info.value.retryable) == (code, retryable)
    with pytest.raises(textract.QuoteReadError) as info:
        textract.read_quote_document("b", "q.pdf", FakeTextract(start_error=FakeClientError(code)))
    assert info.value.code == code


# --- the cost agent with a document quote ---


def test_agent_reads_a_document_quote_and_checks_it():
    seen = {}

    def reader(bucket, key):
        seen.update(bucket=bucket, key=key)
        return textract.read_quote_document(
            bucket, key, FakeTextract(analyze=textract_response(ROWS_PAGE_1))
        )

    out = cost_agent.handle(
        {
            "plan": PLAN,
            "quote": {"vendor": "Sample vendor", "document": {"bucket": "qb", "key": "a.png"}},
        },
        read_document=reader,
    )
    assert seen == {"bucket": "qb", "key": "a.png"}
    assert out["quote_document"] == {"pages": 1, "partial": False, "lines_read": 2}
    assert len(out["quote_check"]["lines"]) == 2


def test_agent_returns_the_reader_error():
    def reader(_b, _k):
        raise textract.QuoteReadError("no_quote_table", "no table found", False)

    out = cost_agent.handle(
        {"plan": PLAN, "quote": {"document": {"bucket": "qb", "key": "a.png"}}},
        read_document=reader,
    )
    assert out == {
        "error": {"code": "no_quote_table", "message": "no table found", "retryable": False}
    }


def test_agent_without_a_reader_says_document_reading_is_not_set_up():
    out = cost_agent.handle({"plan": PLAN, "quote": {"document": {"bucket": "qb", "key": "a.png"}}})
    assert out["error"]["code"] == "not_configured"


def test_typed_lines_win_over_a_document():
    def reader(_b, _k):
        raise AssertionError("must not read the document when lines are given")

    quote = json.loads((FIXTURES / "quote_sample.json").read_text(encoding="utf-8"))
    quote["document"] = {"bucket": "qb", "key": "a.png"}
    out = cost_agent.handle({"plan": PLAN, "quote": quote}, read_document=reader)
    assert "quote_check" in out and "quote_document" not in out
