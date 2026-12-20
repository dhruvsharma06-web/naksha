"""Scorer tests: limit and clause matching, scoring, and the command line."""

import json

import pytest

from evals.rag.run_eval import (
    clause_matches,
    evaluate,
    is_hit,
    limit_in,
    load_retriever,
    main,
    norm,
)


def test_norm_ignores_spacing_case_and_dashes():
    assert norm("30 cm") == norm("30cm")
    assert norm("1 sq. m") == norm("1 sq.m") == norm("1sq.m")
    assert norm("One–Sixth") == "one-sixth"
    assert norm("  north   or\neast ") == "north or east"


@pytest.mark.parametrize(
    ("limit", "text", "found"),
    [
        ("2 m", "doorway height 2 m.", True),
        ("2 m", "head-room of 2.2 m", False),
        ("2 m", "set back 12 m", False),
        ("1.5", "1.50 m wide", False),
        ("1.50", "1.50 m wide", True),
        ("0.3 sq. m", "not less than 0.3 sq.m in area", True),
        ("30 cm", "not be less than 30cm above", True),
        ("east", "the northeast corner", False),
        ("north or east", "on the north or east sides", True),
        ("west side", "the southwest side", False),
        ("9, 11, or 15", "an odd number of stairs—9, 11, or 15 steps", True),
        ("", "anything", False),
    ],
)
def test_limit_in(limit, text, found):
    assert limit_in(limit, text) is found


def test_clause_matches_exact_or_below():
    assert clause_matches("37(14)", ["37(14)(i)"])
    assert clause_matches("37(14)(i)", ["37(13)", "37 (14) (i)"])
    assert not clause_matches("37(1)", ["37(14)"])
    assert not clause_matches("Kitchen, para. 1", ["Kitchen, para. 10"])
    assert clause_matches("table 14", ["Table 14"])
    assert not clause_matches("Table 1", ["Table 14"])


ITEM = {
    "id": "q1",
    "source": "dcpr_2034",
    "question": "door width",
    "expected_clause": "37(14)",
    "expected_limit": "0.9 m",
    "page": 229,
}
HIT = {
    "id": "c1",
    "source": "dcpr_2034",
    "clauses": ["37(13)", "37(14)(i)"],
    "text": "at least 0.9 m wide",
}


def test_is_hit_needs_source_clause_and_limit():
    assert is_hit(ITEM, HIT)
    assert not is_hit(ITEM, {**HIT, "source": "vastu_complete_guide"})
    assert not is_hit(ITEM, {**HIT, "clauses": ["37(15)"]})
    assert not is_hit(ITEM, {**HIT, "text": "at least 0.75 m wide"})
    assert is_hit(ITEM, {"source": "dcpr_2034", "clause": "37(14)", "text": "0.9 m"})  # one label


def test_evaluate_counts_rank_and_sources():
    miss = {"id": "c0", "source": "dcpr_2034", "clauses": ["40(1)"], "text": "0.9 m"}
    items = [ITEM, {**ITEM, "id": "q2", "source": "vastu_complete_guide"}]
    summary = evaluate(items, lambda question, k: [miss, HIT, miss], k=2)
    assert (summary["passed"], summary["total"], summary["pass_rate"]) == (1, 2, 0.5)
    assert summary["results"][0]["rank"] == 2
    assert summary["results"][1]["rank"] is None
    assert summary["by_source"]["dcpr_2034"]["pass_rate"] == 1.0
    assert summary["by_source"]["vastu_complete_guide"]["pass_rate"] == 0.0
    assert evaluate(items, lambda question, k: [miss, miss, HIT], k=2)["passed"] == 0  # cut at k


def _write_jsonl(path, rows):
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")


def test_main_exit_codes(tmp_path, capsys):
    questions, chunks = tmp_path / "q.jsonl", tmp_path / "c.jsonl"
    _write_jsonl(questions, [{**ITEM, "question": "minimum width of a door"}])
    _write_jsonl(chunks, [{**HIT, "text": "Door width at least 0.9 m"}])
    args = ["--questions", str(questions), "--chunks", str(chunks)]
    assert main(args) == 0
    assert "1/1 passed (100%)" in capsys.readouterr().out
    assert main([*args, "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["pass_rate"] == 1.0

    _write_jsonl(chunks, [{**HIT, "text": "Door width at least 0.75 m"}])
    assert main(args) == 1
    assert "failed:" in capsys.readouterr().out
    assert main([*args, "--target", "0"]) == 0

    assert main(["--questions", str(questions), "--chunks", str(tmp_path / "none.jsonl")]) == 2
    assert "rag.build" in capsys.readouterr().err


def test_load_retriever_specs():
    chunks = [{"id": "a", "text": "plinth 30 cm"}]
    assert load_retriever("evals.rag.bm25:make_retriever", chunks)("plinth", 1) == chunks
    with pytest.raises(SystemExit):
        load_retriever("no_colon_here", chunks)
