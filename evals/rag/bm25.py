"""Okapi BM25 over the chunk texts: the offline baseline retriever for the RAG eval.

Pure Python, so the eval runs with no model, no AWS account and no extra package. It is a floor
to beat, not the retriever the product will use.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Callable, Iterable
from typing import Any

K1 = 1.5
B = 0.75

_TOKEN = re.compile(r"\d+(?:\.\d+)?|[a-z]+")
_STOPWORD_TEXT = """a an and are as at be by can do does for from has have how i if in into is it
its may me must my of on or should shall so than that the their there these this to under up was
what when where which who will with within would"""
STOPWORDS = frozenset(_STOPWORD_TEXT.split())


def tokenize(text: str) -> list[str]:
    """Lower-case words and decimal numbers, stopwords dropped, a plural "s" stripped."""
    tokens = []
    for token in _TOKEN.findall(text.lower()):
        if token in STOPWORDS:
            continue
        if len(token) > 3 and token.endswith("s") and not token.endswith("ss"):
            token = token[:-1]
        tokens.append(token)
    return tokens


class BM25:
    """Index of documents (token lists); `scores` ranks them against a query."""

    def __init__(self, docs: Iterable[list[str]], k1: float = K1, b: float = B) -> None:
        self.k1, self.b = k1, b
        self.tf = [Counter(doc) for doc in docs]
        self.lengths = [sum(tf.values()) for tf in self.tf]
        n = len(self.tf)
        self.avgdl = sum(self.lengths) / n if n else 0.0
        df: Counter[str] = Counter()
        for tf in self.tf:
            df.update(tf.keys())
        # The "+ 1" keeps every idf positive, so a common word never lowers a score.
        self.idf = {t: math.log(1 + (n - d + 0.5) / (d + 0.5)) for t, d in df.items()}

    def scores(self, query: list[str]) -> list[float]:
        out = []
        for tf, length in zip(self.tf, self.lengths, strict=True):
            norm = self.k1 * (1 - self.b + self.b * length / self.avgdl) if self.avgdl else 0.0
            score = 0.0
            for term in query:
                f = tf.get(term, 0)
                if f:
                    score += self.idf[term] * f * (self.k1 + 1) / (f + norm)
            out.append(score)
        return out


def make_retriever(
    chunks: list[dict[str, Any]],
) -> Callable[[str, int], list[dict[str, Any]]]:
    """The retriever interface run_eval expects: retrieve(question, k) -> top k chunks."""
    index = BM25(tokenize(chunk["text"]) for chunk in chunks)

    def retrieve(question: str, k: int) -> list[dict[str, Any]]:
        scores = index.scores(tokenize(question))
        ranked = sorted(range(len(chunks)), key=lambda i: (-scores[i], i))
        return [chunks[i] for i in ranked[:k] if scores[i] > 0]

    return retrieve
