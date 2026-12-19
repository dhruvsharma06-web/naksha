"""Build the local RAG corpus: fetch each source, extract its text and chunk it.

    uv run python -m rag.build                     # all sources -> rag/cache/chunks.jsonl
    uv run python -m rag.build --source dcpr_2034  # one source

Needs network access to the source URLs (once; later runs reuse the cache) and pdftotext.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

from rag.chunk import MAX_CHARS, chunk_text
from rag.fetch import CACHE, MANIFEST, SourceError, extract, fetch, load_manifest


def build(
    cache: Path = CACHE,
    manifest: Path = MANIFEST,
    only: list[str] | None = None,
    max_chars: int = MAX_CHARS,
) -> Path:
    """Write cache/chunks.jsonl and return its path."""
    sources = load_manifest(manifest)
    if only:
        unknown = sorted(set(only) - {s["id"] for s in sources})
        if unknown:
            raise SourceError(f"unknown source id(s): {', '.join(unknown)}")
        sources = [s for s in sources if s["id"] in only]
    chunks: list[dict] = []
    for source in sources:
        text = extract(source, fetch(source, cache), cache).read_text(encoding="utf-8")
        chunks += chunk_text(text, source, max_chars)
    out = cache / "chunks.jsonl"
    with out.open("w", encoding="utf-8") as f:
        for chunk in chunks:
            f.write(json.dumps(chunk, ensure_ascii=False) + "\n")
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--source", action="append", help="source id; repeat for more")
    parser.add_argument("--cache", type=Path, default=CACHE)
    parser.add_argument("--max-chars", type=int, default=MAX_CHARS)
    args = parser.parse_args(argv)
    try:
        out = build(args.cache, only=args.source, max_chars=args.max_chars)
    except SourceError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    counts = Counter(json.loads(line)["source"] for line in out.open(encoding="utf-8"))
    for source, n in sorted(counts.items()):
        print(f"{source}: {n} chunks")
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
