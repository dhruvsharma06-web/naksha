"""BM25 baseline tests on tiny corpora."""

from evals.rag.bm25 import BM25, make_retriever, tokenize


def test_tokenize_words_decimals_stopwords_and_plurals():
    assert tokenize("What is the minimum height of Rooms? 2.75 m, 4.2 m") == [
        "minimum",
        "height",
        "room",
        "2.75",
        "m",
        "4.2",
        "m",
    ]
    assert tokenize("glass class bus") == [
        "glass",
        "class",
        "bus",
    ]  # no stripped "ss" or short words


def test_rare_term_outweighs_common_term():
    docs = [["room", "door"], ["room", "window"], ["room", "kitchen"], ["room", "door", "door"]]
    scores = BM25(docs).scores(["kitchen", "room"])
    assert max(range(4), key=scores.__getitem__) == 2


def test_term_frequency_saturates_and_length_normalises():
    index = BM25(
        [["door", "wall"], ["door"] + ["wall"] * 20, ["door"] * 10 + ["wall"]] + [["x"]] * 5
    )
    short, long, repeated = index.scores(["door"])[:3]
    assert short > long  # same count, longer text scores lower
    assert short < repeated < 10 * short  # ten times the count is far from ten times the score


def test_retriever_ranks_limits_and_drops_zero_scores():
    chunks = [
        {"id": "a", "text": "Plinth height shall not be less than 30 cm"},
        {"id": "b", "text": "Kitchen window not less than 1 sq.m"},
        {"id": "c", "text": "Doors at least 0.9 m wide; plinth of a garage"},
    ]
    retrieve = make_retriever(chunks)
    assert [c["id"] for c in retrieve("minimum plinth height", 5)] == ["a", "c"]
    assert [c["id"] for c in retrieve("minimum plinth height", 1)] == ["a"]
    assert retrieve("staircase handrail", 5) == []


def test_empty_corpus():
    assert make_retriever([])("anything", 5) == []
