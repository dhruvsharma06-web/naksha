"""Score a retriever on the RAG eval set (evals/rag/questions.jsonl).

A question passes when one of the top k chunks the retriever returns
  - comes from the expected source,
  - carries the expected clause label, or one under it ("37(14)" is matched by "37(14)(i)"), and
  - contains the expected limit text (spacing, case and dash style ignored).

Usage (after `uv run python -m rag.build` has made rag/cache/chunks.jsonl):
    uv run python -m evals.rag.run_eval                      # BM25 baseline
    uv run python -m evals.rag.run_eval --retriever pkg.mod:factory --k 5 --target 0.9
    RAG_KB_ID=<id> uv run python -m evals.rag.run_eval --retriever kb   # the Bedrock KB (rag/kb.py)

A custom retriever is `factory(chunks) -> retrieve(question, k) -> list[chunk]`, where each chunk
is a dict with "source", "clauses" (or "clause") and "text". Exit code 1 when the pass rate is
below the target, 2 when an input file is missing, 3 when the retriever fails.
"""

from __future__ import annotations

import argparse
import importlib
import json
import re
import sys
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
QUESTIONS = HERE / "questions.jsonl"
CHUNKS = ROOT / "rag" / "cache" / "chunks.jsonl"
FIELDS = ("id", "source", "question", "expected_clause", "expected_limit", "page")

Chunk = dict[str, Any]
Retrieve = Callable[[str, int], list[Chunk]]

_DASHES = str.maketrans(dict.fromkeys("‐‑‒–—―−", "-"))


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def norm(text: str) -> str:
    """Lower case, one dash style, single spaces, no space inside "30 cm" or "sq. m"."""
    s = " ".join(text.lower().translate(_DASHES).split())
    s = re.sub(r"(?<=\d) (?=[a-z%])", "", s)
    return re.sub(r"(?<=[a-z]\.) (?=[a-z])", "", s)


def limit_in(limit: str, text: str) -> bool:
    """True when the limit occurs in the text as a whole number or word, not inside a longer one."""
    lim = norm(limit)
    if not lim:
        return False
    pattern = re.escape(lim)
    if lim[0].isdigit():
        pattern = r"(?<!\d)(?<!\d\.)" + pattern  # "2m" is not found in "12m" or "2.2m"
    elif lim[0].isalpha():
        pattern = r"(?<![a-z])" + pattern  # "east" is not found in "northeast"
    if lim[-1].isdigit():
        pattern += r"(?!\.?\d)"  # "1.5" is not found in "1.50" or "15"
    elif lim[-1].isalpha():
        pattern += r"(?![a-z])"
    return re.search(pattern, norm(text)) is not None


def _label(text: str) -> str:
    return "".join(text.lower().split())


def clause_matches(expected: str, labels: Iterable[str]) -> bool:
    want = _label(expected)
    return any(got == want or got.startswith(want + "(") for got in map(_label, labels))


def chunk_labels(chunk: Chunk) -> list[str]:
    labels = chunk.get("clauses")
    if labels is None:
        labels = [chunk["clause"]] if chunk.get("clause") else []
    return list(labels)


def is_hit(item: dict[str, Any], chunk: Chunk) -> bool:
    return (
        chunk.get("source") == item["source"]
        and clause_matches(item["expected_clause"], chunk_labels(chunk))
        and limit_in(item["expected_limit"], chunk.get("text", ""))
    )


def load_retriever(spec: str, chunks: list[Chunk]) -> Retrieve:
    if spec == "bm25":
        from evals.rag.bm25 import make_retriever

        return make_retriever(chunks)
    if spec == "kb":
        from rag.kb import kb_factory

        return kb_factory(chunks)
    module, _, name = spec.partition(":")
    if not module or not name:
        raise SystemExit(f"--retriever must be 'bm25', 'kb' or 'module:factory', got {spec!r}")
    return getattr(importlib.import_module(module), name)(chunks)


def evaluate(items: list[dict[str, Any]], retrieve: Retrieve, k: int) -> dict[str, Any]:
    results = []
    for item in items:
        top = retrieve(item["question"], k)[:k]
        rank = next((i + 1 for i, chunk in enumerate(top) if is_hit(item, chunk)), None)
        results.append(
            {
                "id": item["id"],
                "source": item["source"],
                "passed": rank is not None,
                "rank": rank,
                "question": item["question"],
                "expected_clause": item["expected_clause"],
                "expected_limit": item["expected_limit"],
                "retrieved": [
                    {"id": c.get("id"), "source": c.get("source"), "clauses": chunk_labels(c)}
                    for c in top
                ],
            }
        )
    by_source: dict[str, dict[str, Any]] = {}
    for r in results:
        s = by_source.setdefault(r["source"], {"passed": 0, "total": 0})
        s["total"] += 1
        s["passed"] += r["passed"]
    for s in by_source.values():
        s["pass_rate"] = s["passed"] / s["total"]
    passed = sum(r["passed"] for r in results)
    return {
        "k": k,
        "passed": passed,
        "total": len(results),
        "pass_rate": passed / len(results) if results else 0.0,
        "by_source": by_source,
        "results": results,
    }


def report(summary: dict[str, Any], retriever: str, target: float) -> str:
    lines = [
        f"retriever {retriever}, top {summary['k']}: {summary['passed']}/{summary['total']}"
        f" passed ({summary['pass_rate']:.0%}); target {target:.0%}",
    ]
    for source, s in sorted(summary["by_source"].items()):
        lines.append(f"  {source}: {s['passed']}/{s['total']} ({s['pass_rate']:.0%})")
    failed = [r for r in summary["results"] if not r["passed"]]
    if failed:
        lines.append("failed:")
    for r in failed:
        got = "; ".join(",".join(c["clauses"][:3]) or "-" for c in r["retrieved"]) or "nothing"
        lines.append(f"  {r['id']}: want {r['expected_clause']} / {r['expected_limit']!r}")
        lines.append(f"    q: {r['question']}")
        lines.append(f"    got: {got}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--questions", type=Path, default=QUESTIONS)
    parser.add_argument("--chunks", type=Path, default=CHUNKS)
    parser.add_argument("--retriever", default="bm25", help="'bm25', 'kb' or 'module:factory'")
    parser.add_argument("--k", type=int, default=5)
    parser.add_argument("--target", type=float, default=0.9)
    parser.add_argument("--json", action="store_true", help="print the full result as JSON")
    args = parser.parse_args(argv)
    # The knowledge base holds its own copy of the chunks, so only local retrievers need the file.
    needed = [(args.questions, "")]
    if args.retriever != "kb":
        needed.append((args.chunks, " (run: uv run python -m rag.build)"))
    for path, hint in needed:
        if not path.exists():
            print(f"missing {path}{hint}", file=sys.stderr)
            return 2
    chunks = load_jsonl(args.chunks) if args.retriever != "kb" else []
    try:
        summary = evaluate(
            load_jsonl(args.questions), load_retriever(args.retriever, chunks), args.k
        )
    except RuntimeError as exc:  # e.g. rag.kb.RetrievalError: the retriever itself failed
        print(f"retriever failed: {exc}", file=sys.stderr)
        return 3
    print(
        json.dumps(summary, indent=2) if args.json else report(summary, args.retriever, args.target)
    )
    return 0 if summary["pass_rate"] >= args.target else 1


if __name__ == "__main__":
    sys.exit(main())
