# RAG eval

50 questions with the clause and limit that answer them, checked by hand against the source PDFs, and a scorer that runs any retriever against them. Target: 90% of questions answered in the top 5.

| File | What it does |
|---|---|
| `questions.jsonl` | `{id, source, question, expected_clause, expected_limit, page}`. 38 DCPR 2034, 12 Vastu guide. About half are asked in a homeowner's words ("How narrow can a bedroom be?") rather than the regulation's. |
| `run_eval.py` | Scorer and command line. |
| `bm25.py` | Okapi BM25 baseline (pure Python) so the harness runs offline. |
| `tests/` | Scorer and BM25 tests; checks of the question set, and, when `rag/cache` is built, that each limit is on its stated page and that some chunk answers each question. |

```bash
uv run python -m rag.build                                  # once: makes rag/cache/chunks.jsonl
uv run python -m evals.rag.run_eval                         # BM25, top 5, target 0.9
uv run python -m evals.rag.run_eval --retriever my.module:factory --k 5 --json
uv run pytest evals/rag
```

A question passes when one of the top k chunks comes from the expected source, carries the expected clause or one under it (`37(14)` is matched by `37(14)(i)`), and contains the limit text. Spacing, case and dash style are ignored; numbers and words must match whole (`2 m` is not found in `2.2 m`, `east` not in `northeast`). Exit code 1 below the target, 2 when an input is missing.

A custom retriever is `factory(chunks) -> retrieve(question, k) -> list[chunk]`, where a chunk has `source`, `clauses` (or `clause`) and `text`.

## Baseline

BM25 on 2026-12-13: 40/50 (80%). DCPR 29/38, Vastu 11/12. It misses where the question's words differ from the regulation's ("bedroom" vs "habitable room", "toilet" vs "W.C.", "steps" vs "risers"). That is the gap the product retriever has to close to reach 90%.
