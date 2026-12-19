"""The eval set itself: shape always; against the real source text when the cache is built."""

from collections import Counter

import pytest

from evals.rag.run_eval import CHUNKS, FIELDS, QUESTIONS, ROOT, is_hit, limit_in, load_jsonl
from rag.chunk import split_pages
from rag.fetch import load_manifest

ITEMS = load_jsonl(QUESTIONS)
SOURCES = {s["id"]: s for s in load_manifest()}


def test_fifty_questions_with_unique_ids_and_all_fields():
    assert len(ITEMS) == 50
    assert len({item["id"] for item in ITEMS}) == 50
    for item in ITEMS:
        assert set(item) == set(FIELDS), item["id"]
        assert all(item[f] for f in FIELDS), item["id"]
        assert isinstance(item["page"], int), item["id"]
        assert item["source"] in SOURCES, item["id"]


def test_both_sources_are_covered():
    counts = Counter(item["source"] for item in ITEMS)
    assert counts["dcpr_2034"] >= 30
    assert counts["vastu_complete_guide"] >= 10


def test_no_question_gives_away_its_limit():
    for item in ITEMS:
        assert not limit_in(item["expected_limit"], item["question"]), item["id"]


needs_cache = pytest.mark.skipif(
    not CHUNKS.exists()
    or not all((ROOT / "rag" / "cache" / f"{sid}.txt").exists() for sid in SOURCES),
    reason="source cache not built (run: uv run python -m rag.build)",
)


@needs_cache
def test_each_limit_is_on_its_stated_page():
    pages = {
        sid: split_pages((ROOT / "rag" / "cache" / f"{sid}.txt").read_text(encoding="utf-8"))
        for sid in SOURCES
    }
    for item in ITEMS:
        pdf_page = item["page"] + SOURCES[item["source"]].get("page_offset", 0)
        text = pages[item["source"]][pdf_page - 1]
        assert limit_in(item["expected_limit"], text), item["id"]


@needs_cache
def test_each_question_has_a_chunk_that_answers_it():
    chunks = load_jsonl(CHUNKS)
    for item in ITEMS:
        assert any(is_hit(item, chunk) for chunk in chunks), item["id"]
