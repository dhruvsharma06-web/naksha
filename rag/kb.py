"""Bedrock Knowledge Base side of the rule corpus: export for upload, and a retriever.

Export (no AWS needed): one text file per chunk plus the metadata file Bedrock reads beside it.

    uv run python -m rag.kb export                 # rag/cache/chunks.jsonl -> rag/cache/kb/

Upload rag/cache/kb/ to the knowledge base's S3 data source and sync it with the chunking
strategy set to NONE: the files are already clause-sized chunks (rag/chunk.py), and Bedrock's own
chunking would split clauses apart again.

Retrieve: ``make_kb_retriever(kb_id)`` returns ``retrieve(question, k) -> list[chunk]``, the same
interface as the BM25 baseline (evals/rag/bm25.py), so the eval and the compliance agent can use
either. Chunks come back in the shape rag/chunk.py writes (id, source, clause, clauses, page,
text) plus ``score``. The boto3 client is injected in tests; no test calls AWS.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from rag.fetch import CACHE

CHUNKS = CACHE / "chunks.jsonl"
KB_DIR = CACHE / "kb"
MAX_RESULTS = 100  # the most Bedrock's retrieve call returns
DEFAULT_REGION = "ap-south-1"
ENV_KB_ID = "RAG_KB_ID"

Chunk = dict[str, Any]
Retrieve = Callable[[str, int], list[Chunk]]


class RetrievalError(RuntimeError):
    """The knowledge base could not answer. ``code`` is the AWS error code when there is one."""

    def __init__(self, code: str, message: str, retryable: bool) -> None:
        super().__init__(message)
        self.code = code
        self.retryable = retryable


# Codes that pass if retried; everything else (access, validation, missing KB) needs a fix.
_RETRYABLE = {
    "ThrottlingException",
    "ServiceQuotaExceededException",
    "InternalServerException",
    "ServiceUnavailableException",
    "DependencyFailedException",
    "BadGatewayException",
}


def kb_metadata(chunk: Chunk) -> dict[str, Any]:
    """The ``.metadata.json`` body for one chunk. Lists of strings and numbers are both allowed."""
    clauses = chunk.get("clauses") or ([chunk["clause"]] if chunk.get("clause") else [])
    attrs: dict[str, Any] = {
        "chunk_id": chunk["id"],
        "source": chunk["source"],
        "clause": chunk.get("clause") or (clauses[0] if clauses else ""),
        "clauses": list(clauses),
    }
    if isinstance(chunk.get("page"), int):
        attrs["page"] = chunk["page"]
    return {"metadataAttributes": attrs}


def export_kb(chunks_path: Path = CHUNKS, out_dir: Path = KB_DIR) -> int:
    """Write ``<id>.txt`` and ``<id>.txt.metadata.json`` per chunk; return how many were written."""
    if not chunks_path.exists():
        raise FileNotFoundError(f"{chunks_path} is missing (run: uv run python -m rag.build)")
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("*.txt*"):
        old.unlink()  # a chunk dropped from the corpus must not linger in the upload
    count = 0
    with chunks_path.open(encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            chunk = json.loads(line)
            name = f"{chunk['id']}.txt"
            (out_dir / name).write_text(chunk["text"], encoding="utf-8")
            meta = json.dumps(kb_metadata(chunk), ensure_ascii=False, indent=2)
            (out_dir / f"{name}.metadata.json").write_text(meta + "\n", encoding="utf-8")
            count += 1
    return count


def _as_list(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(v) for v in value]
    if isinstance(value, str) and value:
        return [value]
    return []


def result_to_chunk(result: dict[str, Any]) -> Chunk:
    """One ``retrievalResults`` entry, mapped back to the corpus chunk shape."""
    meta = result.get("metadata") or {}
    clauses = _as_list(meta.get("clauses")) or _as_list(meta.get("clause"))
    page = meta.get("page")
    return {
        "id": meta.get("chunk_id", ""),
        "source": meta.get("source", ""),
        "clause": meta.get("clause") or (clauses[0] if clauses else ""),
        "clauses": clauses,
        "page": int(page) if isinstance(page, int | float) else None,
        "text": (result.get("content") or {}).get("text", ""),
        "score": result.get("score"),
    }


def make_kb_retriever(kb_id: str, client: Any = None, region: str | None = None) -> Retrieve:
    """``retrieve(question, k)`` against a Bedrock Knowledge Base."""
    kb_id = (kb_id or "").strip()
    if not kb_id:
        raise ValueError("a knowledge base id is needed")
    if client is None:
        import boto3  # only when a real client is needed; tests inject a fake

        client = boto3.client(
            "bedrock-agent-runtime",
            region_name=region or os.environ.get("AWS_REGION", DEFAULT_REGION),
        )

    def retrieve(question: str, k: int) -> list[Chunk]:
        if not isinstance(question, str) or not question.strip():
            raise ValueError("the question must be a non-empty string")
        k = max(1, min(int(k), MAX_RESULTS))
        try:
            response = client.retrieve(
                knowledgeBaseId=kb_id,
                retrievalQuery={"text": question},
                retrievalConfiguration={"vectorSearchConfiguration": {"numberOfResults": k}},
            )
        except Exception as exc:
            code = getattr(exc, "response", {}).get("Error", {}).get("Code", type(exc).__name__)
            raise RetrievalError(
                code, f"knowledge base retrieve failed ({code})", code in _RETRYABLE
            ) from exc
        return [result_to_chunk(r) for r in response.get("retrievalResults", [])][:k]

    return retrieve


def retriever_from_env(client: Any = None) -> Retrieve | None:
    """The KB retriever when RAG_KB_ID is set, else None (the caller works without retrieval)."""
    kb_id = os.environ.get(ENV_KB_ID, "").strip()
    return make_kb_retriever(kb_id, client) if kb_id else None


def kb_factory(_chunks: list[Chunk]) -> Retrieve:
    """run_eval factory: ``--retriever kb`` scores the real knowledge base named by RAG_KB_ID."""
    retrieve = retriever_from_env()
    if retrieve is None:
        raise SystemExit(f"{ENV_KB_ID} is not set; it names the Bedrock knowledge base to score")
    return retrieve


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    export = sub.add_parser("export", help="write the KB upload folder from chunks.jsonl")
    export.add_argument("--chunks", type=Path, default=CHUNKS)
    export.add_argument("--out", type=Path, default=KB_DIR)
    args = parser.parse_args(argv)
    try:
        count = export_kb(args.chunks, args.out)
    except FileNotFoundError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(f"wrote {count} chunks to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
