"""Compliance agent tests. No AWS calls: the model is replaced by a fake that calls the tool."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from starlette.testclient import TestClient

from agents.compliance import agent as rules_agent
from agents.compliance import checks

FIXTURES = Path(__file__).resolve().parents[3] / "fixtures"
PLAN = json.loads((FIXTURES / "plan_2bhk.json").read_text(encoding="utf-8"))


class FakeResult:
    def __init__(self, text: str) -> None:
        self.text = text
        self.metrics = SimpleNamespace(
            accumulated_usage={"inputTokens": 200, "outputTokens": 50, "totalTokens": 250}
        )

    def __str__(self) -> str:
        return self.text + "\n"


def fake_factory():
    """A fake agent that calls its first tool, as the model would, then replies."""
    seen: dict = {}

    def factory(tools):
        seen["tools"] = tools

        def agent(question):
            seen["question"] = question
            seen["tool_output"] = tools[0]()
            return FakeResult("The living room needs 3.88 m² of windows (Regulation 40(1)(a)).")

        return agent

    factory.seen = seen  # type: ignore[attr-defined]
    return factory


def must_not_build(_tools):
    raise AssertionError("the model must not be called")


def test_get_findings_tool_returns_the_findings_given():
    findings = checks.check(PLAN)
    get_findings = rules_agent.make_findings_tool(findings)
    assert get_findings.tool_name == "get_findings"
    out = get_findings()
    assert out["findings"] == findings
    assert out["not_checked"] == list(checks.NOT_CHECKED)
    assert {s["rule_source"] for s in out["sources"]} == {
        "DCPR 2034 (Greater Mumbai)",
        "Complete Vastu Guide (Vastu Sastra)",
    }
    assert all(s["caveat"] for s in out["sources"])


def test_no_question_means_no_model_call():
    out = rules_agent.handle({"plan": PLAN}, must_not_build)
    assert out["findings"] == checks.check(PLAN)
    assert out["rules_checked"] == checks.rules_checked()
    assert "answer" not in out


def test_question_is_answered_from_the_tool():
    factory = fake_factory()
    out = rules_agent.handle({"plan": PLAN, "question": "Why is the living room flagged?"}, factory)
    assert out["answer"] == "The living room needs 3.88 m² of windows (Regulation 40(1)(a))."
    assert out["usage"] == {"input_tokens": 200, "output_tokens": 50, "total_tokens": 250}
    assert out["model_id"] == "unknown"
    assert factory.seen["question"] == "Why is the living room flagged?"
    assert factory.seen["tool_output"]["findings"] == out["findings"]


@pytest.mark.parametrize(
    "payload",
    [
        None,
        [],
        {"plan": "x"},
        {"plan": PLAN, "question": ""},
        {"plan": PLAN, "question": 5},
        {"plan": PLAN, "question": "x" * (rules_agent.MAX_QUESTION_CHARS + 1)},
    ],
)
def test_bad_payloads(payload):
    out = rules_agent.handle(payload, must_not_build)
    assert out["error"]["code"] == "bad_request"
    assert out["error"]["retryable"] is False


def test_invalid_plan():
    out = rules_agent.handle({"plan": {"units": "m", "floors": []}}, must_not_build)
    assert out["error"]["code"] == "plan_invalid"


def test_build_agent_requires_model_id(monkeypatch):
    monkeypatch.delenv("COMPLIANCE_MODEL_ID", raising=False)
    with pytest.raises(RuntimeError, match="COMPLIANCE_MODEL_ID"):
        rules_agent.build_agent([])


def test_build_agent_registers_the_tool(monkeypatch):
    # Building a BedrockModel creates a boto3 client but makes no network call.
    monkeypatch.setenv("COMPLIANCE_MODEL_ID", "test-model-id")
    monkeypatch.setenv("AWS_REGION", "ap-south-1")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    agent = rules_agent.build_agent([rules_agent.make_findings_tool(checks.check(PLAN))])
    assert agent.model.config["model_id"] == "test-model-id"
    assert agent.system_prompt == rules_agent.SYSTEM_PROMPT
    assert agent.tool_names == ["get_findings"]
    result = agent.tool.get_findings(record_direct_tool_call=False)
    assert result["status"] == "success"
    assert "Regulation 40(1)(a), p. 244" in json.dumps(result["content"])


def test_runtime_entrypoint(monkeypatch):
    monkeypatch.setattr(rules_agent, "agent_factory", must_not_build)
    client = TestClient(rules_agent.app)
    assert client.get("/ping").status_code == 200
    res = client.post("/invocations", json={"plan": PLAN})
    assert res.status_code == 200
    assert res.json()["findings"] == checks.check(PLAN)


@pytest.mark.parametrize(
    ("where", "code", "retryable"),
    [("factory", "model_not_configured", False), ("call", "model_unavailable", True)],
)
def test_model_failure_keeps_the_findings(where, code, retryable, caplog):
    def factory(_tools):
        if where == "factory":
            raise RuntimeError("COMPLIANCE_MODEL_ID is not set")

        def agent(_question):
            raise TimeoutError("arn:aws:bedrock:secret-detail")

        return agent

    with caplog.at_level("ERROR", logger="agents.compliance.agent"):
        out = rules_agent.handle({"plan": PLAN, "question": "Is the plan fine?"}, factory)
    assert out["findings"] == checks.check(PLAN)
    assert "answer" not in out
    assert out["answer_error"]["code"] == code
    assert out["answer_error"]["retryable"] is retryable
    assert "arn:" not in out["answer_error"]["message"]
    assert caplog.records and caplog.records[-1].exc_info


# --- lookup_clause: the optional knowledge base tool (fake retriever, no AWS) ---

SAMPLE_PASSAGE = {  # sample data for the test, not a real knowledge base result
    "id": "dcpr_2034-0001",
    "source": "dcpr_2034",
    "clause": "40(1)(a)",
    "clauses": ["40(1)(a)"],
    "page": 244,
    "text": "Every habitable room shall have windows of at least one-sixth of its floor area.",
    "score": 0.9,
}


def test_lookup_tool_returns_passages_from_the_retriever():
    seen = {}

    def retrieve(query, k):
        seen.update(query=query, k=k)
        return [SAMPLE_PASSAGE]

    lookup = rules_agent.make_lookup_tool(retrieve)
    assert lookup.tool_name == "lookup_clause"
    out = lookup("  DCPR 40(1)(a) windows  ")
    assert seen == {"query": "DCPR 40(1)(a) windows", "k": rules_agent.LOOKUP_RESULTS}
    assert out == {
        "passages": [
            {
                "source": "dcpr_2034",
                "clause": "40(1)(a)",
                "page": 244,
                "text": SAMPLE_PASSAGE["text"],
            }
        ]
    }


def test_lookup_tool_cuts_long_queries_and_refuses_empty_ones():
    queries = []
    lookup = rules_agent.make_lookup_tool(lambda q, k: queries.append(q) or [])
    assert lookup("   ")["error"]
    lookup("x" * 5000)
    assert len(queries[0]) == rules_agent.MAX_LOOKUP_CHARS


def test_lookup_tool_reports_a_failed_lookup_without_crashing(caplog):
    from rag.kb import RetrievalError

    def retrieve(_q, _k):
        raise RetrievalError("ThrottlingException", "slow down", True)

    out = rules_agent.make_lookup_tool(retrieve)("40(1)(a)")
    assert out == {"passages": [], "error": "the rule lookup failed (ThrottlingException)"}
    assert "ThrottlingException" in caplog.text


def test_lookup_tool_is_offered_only_with_a_retriever():
    without = fake_factory()
    rules_agent.handle({"plan": PLAN, "question": "Is the kitchen fine?"}, without)
    assert [t.tool_name for t in without.seen["tools"]] == ["get_findings"]

    with_kb = fake_factory()
    out = rules_agent.handle(
        {"plan": PLAN, "question": "Is the kitchen fine?"}, with_kb, lambda q, k: [SAMPLE_PASSAGE]
    )
    assert [t.tool_name for t in with_kb.seen["tools"]] == ["get_findings", "lookup_clause"]
    # Retrieval never changes the findings: they still come only from the checks.
    assert out["findings"] == checks.check(PLAN)


def test_entrypoint_uses_the_kb_named_in_the_environment(monkeypatch):
    seen = {}
    monkeypatch.setattr(rules_agent, "retriever_from_env", lambda: "sentinel-retriever")
    monkeypatch.setattr(
        rules_agent, "handle", lambda payload, factory, retrieve: seen.update(r=retrieve) or {}
    )
    rules_agent.invoke({"plan": PLAN})
    assert seen["r"] == "sentinel-retriever"
