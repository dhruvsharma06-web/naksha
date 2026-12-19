"""Tests for rag/kb.py. No AWS calls: the bedrock-agent-runtime client is a fake.

The retrieve responses below are hand-made in the shape the Bedrock API documents. They are
sample data for the tests, not output of a real knowledge base.
"""

from __future__ import annotations

import json

import pytest

from rag import kb

CHUNKS = [
    {
        "id": "dcpr_2034-0001",
        "source": "dcpr_2034",
        "clause": "37(1)",
        "clauses": ["37(1)", "37(1)(a)"],
        "page": 210,
        "text": (
            "DCPR 2034 | Regulation 37 | 37(1) | page 210\nA habitable room shall be 9.5 sq. m."
        ),
    },
    {
        "id": "vastu_guide-0002",
        "source": "vastu_guide",
        "clause": "4.2",
        "page": 12,
        "text": "Vastu | Section 4 | 4.2 | page 12\nKitchen in the south-east.",
    },
]


def write_chunks(tmp_path):
    path = tmp_path / "chunks.jsonl"
    path.write_text("\n".join(json.dumps(c) for c in CHUNKS) + "\n\n", encoding="utf-8")
    return path


class FakeClient:
    def __init__(self, response=None, error=None):
        self.response = response or {}
        self.error = error
        self.calls: list[dict] = []

    def retrieve(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return self.response


class FakeClientError(Exception):
    """Shaped like botocore's ClientError: the code sits in response['Error']['Code']."""

    def __init__(self, code):
        super().__init__(code)
        self.response = {"Error": {"Code": code, "Message": "sample"}}


SAMPLE_RESPONSE = {
    "retrievalResults": [
        {
            "content": {"text": CHUNKS[0]["text"]},
            "score": 0.82,
            "metadata": {
                "chunk_id": "dcpr_2034-0001",
                "source": "dcpr_2034",
                "clause": "37(1)",
                "clauses": ["37(1)", "37(1)(a)"],
                "page": 210.0,
                "x-amz-bedrock-kb-source-uri": "s3://sample/dcpr_2034-0001.txt",
            },
        },
        {"content": {"text": "no metadata here"}, "score": 0.1},
    ]
}


def test_export_writes_one_text_and_one_metadata_file_per_chunk(tmp_path):
    out = tmp_path / "kb"
    out.mkdir()
    (out / "stale-0001.txt").write_text("old", encoding="utf-8")
    assert kb.export_kb(write_chunks(tmp_path), out) == 2
    names = sorted(p.name for p in out.iterdir())
    assert names == [
        "dcpr_2034-0001.txt",
        "dcpr_2034-0001.txt.metadata.json",
        "vastu_guide-0002.txt",
        "vastu_guide-0002.txt.metadata.json",
    ]
    assert (out / "dcpr_2034-0001.txt").read_text(encoding="utf-8") == CHUNKS[0]["text"]
    meta = json.loads((out / "dcpr_2034-0001.txt.metadata.json").read_text(encoding="utf-8"))
    assert meta == {
        "metadataAttributes": {
            "chunk_id": "dcpr_2034-0001",
            "source": "dcpr_2034",
            "clause": "37(1)",
            "clauses": ["37(1)", "37(1)(a)"],
            "page": 210,
        }
    }


def test_metadata_falls_back_to_the_single_clause():
    meta = kb.kb_metadata(CHUNKS[1])["metadataAttributes"]
    assert meta["clauses"] == ["4.2"]
    assert meta["clause"] == "4.2"


def test_export_without_chunks_says_how_to_make_them(tmp_path):
    with pytest.raises(FileNotFoundError, match="rag.build"):
        kb.export_kb(tmp_path / "missing.jsonl", tmp_path / "kb")
    assert kb.main(["export", "--chunks", str(tmp_path / "missing.jsonl")]) == 2


def test_retrieve_sends_the_query_and_maps_results_back_to_chunks():
    client = FakeClient(SAMPLE_RESPONSE)
    retrieve = kb.make_kb_retriever("KB123", client)
    hits = retrieve("habitable room size", 5)
    assert client.calls == [
        {
            "knowledgeBaseId": "KB123",
            "retrievalQuery": {"text": "habitable room size"},
            "retrievalConfiguration": {"vectorSearchConfiguration": {"numberOfResults": 5}},
        }
    ]
    assert hits[0] == {
        "id": "dcpr_2034-0001",
        "source": "dcpr_2034",
        "clause": "37(1)",
        "clauses": ["37(1)", "37(1)(a)"],
        "page": 210,
        "text": CHUNKS[0]["text"],
        "score": 0.82,
    }
    # A result without metadata still comes back, with empty fields, never invented ones.
    assert hits[1]["source"] == "" and hits[1]["clauses"] == [] and hits[1]["page"] is None


def test_retrieved_chunks_score_with_the_eval_matcher():
    from evals.rag.run_eval import is_hit

    hit = kb.make_kb_retriever("KB123", FakeClient(SAMPLE_RESPONSE))("room", 3)[0]
    item = {"source": "dcpr_2034", "expected_clause": "37(1)", "expected_limit": "9.5 sq. m"}
    assert is_hit(item, hit)


@pytest.mark.parametrize(("asked", "sent"), [(0, 1), (-4, 1), (7, 7), (500, kb.MAX_RESULTS)])
def test_k_is_kept_within_what_bedrock_allows(asked, sent):
    client = FakeClient({"retrievalResults": []})
    kb.make_kb_retriever("KB123", client)("q", asked)
    assert client.calls[0]["retrievalConfiguration"]["vectorSearchConfiguration"] == {
        "numberOfResults": sent
    }


def test_empty_question_and_empty_kb_id_are_refused():
    with pytest.raises(ValueError):
        kb.make_kb_retriever("  ", FakeClient())
    with pytest.raises(ValueError):
        kb.make_kb_retriever("KB123", FakeClient())("   ", 3)


@pytest.mark.parametrize(
    ("code", "retryable"),
    [
        ("ThrottlingException", True),
        ("AccessDeniedException", False),
        ("ResourceNotFoundException", False),
    ],
)
def test_aws_errors_become_retrieval_errors(code, retryable):
    retrieve = kb.make_kb_retriever("KB123", FakeClient(error=FakeClientError(code)))
    with pytest.raises(kb.RetrievalError) as info:
        retrieve("q", 3)
    assert info.value.code == code
    assert info.value.retryable is retryable


def test_retriever_from_env(monkeypatch):
    monkeypatch.delenv(kb.ENV_KB_ID, raising=False)
    assert kb.retriever_from_env(FakeClient()) is None
    monkeypatch.setenv(kb.ENV_KB_ID, "KB9")
    client = FakeClient({"retrievalResults": []})
    kb.retriever_from_env(client)("q", 2)
    assert client.calls[0]["knowledgeBaseId"] == "KB9"


def test_eval_kb_option_needs_the_kb_id(monkeypatch):
    from evals.rag.run_eval import load_retriever

    monkeypatch.delenv(kb.ENV_KB_ID, raising=False)
    with pytest.raises(SystemExit, match="RAG_KB_ID"):
        load_retriever("kb", [])
