"""Cost agent tests. No AWS calls: the model is replaced by a fake that calls the tool."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from starlette.testclient import TestClient

from agents.cost import agent as cost_agent
from agents.cost import boq

FIXTURES = Path(__file__).resolve().parents[3] / "fixtures"
PLAN = json.loads((FIXTURES / "plan_2bhk.json").read_text(encoding="utf-8"))


class FakeResult:
    def __init__(self, text: str) -> None:
        self.text = text
        self.metrics = SimpleNamespace(
            accumulated_usage={"inputTokens": 120, "outputTokens": 40, "totalTokens": 160}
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
            return FakeResult("You need 22.13 m3 of 230 mm brick masonry.")

        return agent

    factory.seen = seen  # type: ignore[attr-defined]
    return factory


def must_not_build(_tools):
    raise AssertionError("the model must not be called")


# ---------------------------------------------------------------------------
# the tool


def test_get_boq_tool_returns_the_lines_given():
    lines = boq.takeoff(PLAN)
    get_boq = cost_agent.make_boq_tool(lines)
    assert get_boq.tool_name == "get_boq"
    out = get_boq()
    assert out["lines"] == lines
    assert {a["name"] for a in out["assumptions"]} == set(boq.ASSUMPTIONS)
    assert out["not_measured"] == list(boq.NOT_MEASURED)
    json.dumps(out)  # the tool result must be plain JSON


# ---------------------------------------------------------------------------
# handle


def test_no_question_returns_boq_without_a_model():
    out = cost_agent.handle({"plan": PLAN}, must_not_build)
    assert out["boq"] == boq.takeoff(PLAN)
    assert out["assumptions"] and out["not_measured"]
    assert "answer" not in out


def test_question_runs_the_agent_with_the_tool():
    factory = fake_factory()
    out = cost_agent.handle({"plan": PLAN, "question": "How many bricks?"}, factory)
    assert factory.seen["question"] == "How many bricks?"
    assert factory.seen["tool_output"]["lines"] == out["boq"]
    assert out["answer"] == "You need 22.13 m3 of 230 mm brick masonry."
    assert out["usage"] == {"input_tokens": 120, "output_tokens": 40, "total_tokens": 160}
    assert out["model_id"] == "unknown"
    # the table always comes from code, whatever the model says
    assert out["boq"] == boq.takeoff(PLAN)


@pytest.mark.parametrize(
    "payload",
    [
        None,
        "plan",
        [],
        {},
        {"plan": "x"},
        {"plan": PLAN, "question": ""},
        {"plan": PLAN, "question": "   "},
        {"plan": PLAN, "question": 5},
        {"plan": PLAN, "question": "x" * (cost_agent.MAX_QUESTION_CHARS + 1)},
    ],
)
def test_bad_payloads_are_rejected_without_a_model(payload):
    out = cost_agent.handle(payload, must_not_build)
    assert out["error"]["code"] == "bad_request"
    assert out["error"]["retryable"] is False


def test_invalid_plan_is_reported_without_a_model():
    out = cost_agent.handle(
        {"plan": {"units": "m", "floors": []}, "question": "hi"}, must_not_build
    )
    assert out["error"]["code"] == "plan_invalid"
    assert "plan is not valid" in out["error"]["message"]


def test_model_id_read_safely():
    with_dict = SimpleNamespace(model=SimpleNamespace(config={"model_id": "m-1"}))
    assert cost_agent._model_id(with_dict) == "m-1"
    assert cost_agent._model_id(SimpleNamespace(model=SimpleNamespace(config=None))) == "unknown"
    assert cost_agent._model_id(object()) == "unknown"


def test_build_agent_requires_model_id(monkeypatch):
    monkeypatch.delenv("COST_MODEL_ID", raising=False)
    with pytest.raises(RuntimeError, match="COST_MODEL_ID"):
        cost_agent.build_agent([])


def test_runtime_entrypoint(monkeypatch):
    monkeypatch.setattr(cost_agent, "agent_factory", must_not_build)
    client = TestClient(cost_agent.app)
    assert client.get("/ping").status_code == 200
    res = client.post("/invocations", json={"plan": PLAN})
    assert res.status_code == 200
    assert res.json()["boq"] == boq.takeoff(PLAN)


def test_build_agent_registers_the_tool(monkeypatch):
    # Building a BedrockModel creates a boto3 client but makes no network call.
    monkeypatch.setenv("COST_MODEL_ID", "test-model-id")
    monkeypatch.setenv("AWS_REGION", "ap-south-1")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    lines = boq.takeoff(PLAN)
    agent = cost_agent.build_agent([cost_agent.make_boq_tool(lines)])
    assert agent.model.config["model_id"] == "test-model-id"
    assert agent.system_prompt == cost_agent.SYSTEM_PROMPT
    assert agent.tool_names == ["get_boq"]
    # call the tool through the agent's registry, as the event loop would (no model call)
    result = agent.tool.get_boq(record_direct_tool_call=False)
    assert result["status"] == "success"
    assert "Brick masonry, 230 mm walls" in json.dumps(result["content"])


@pytest.mark.parametrize(
    ("where", "code", "retryable"),
    [("factory", "model_not_configured", False), ("call", "model_unavailable", True)],
)
def test_model_failure_keeps_the_boq(where, code, retryable, caplog):
    def factory(_tools):
        if where == "factory":
            raise RuntimeError("COST_MODEL_ID is not set")

        def agent(_question):
            raise TimeoutError("arn:aws:bedrock:secret-detail")

        return agent

    with caplog.at_level("ERROR", logger="agents.cost.agent"):
        out = cost_agent.handle({"plan": PLAN, "question": "How much plaster?"}, factory)
    assert out["boq"] == boq.takeoff(PLAN)
    assert "answer" not in out
    assert out["answer_error"]["code"] == code
    assert out["answer_error"]["retryable"] is retryable
    assert "arn:" not in out["answer_error"]["message"]  # no internal details leak
    assert caplog.records and caplog.records[-1].exc_info  # the cause is in the logs


QUOTE = json.loads((FIXTURES / "quote_sample.json").read_text(encoding="utf-8"))


def test_quote_is_checked_and_drafted_without_a_model():
    out = cost_agent.handle({"plan": PLAN, "quote": QUOTE}, must_not_build)
    flagged = [c["line_no"] for c in out["quote_check"]["lines"] if c["status"] == "above_range"]
    assert flagged == [2, 5, 11]
    assert out["counter_offer"]["status"] == "awaiting_approval"
    assert out["boq"] == boq.takeoff(PLAN)


def test_question_about_a_quote_gives_the_model_both_tools():
    seen: dict = {}

    def factory(tools):
        seen["tools"] = tools

        def agent(_question):
            seen["quote"] = tools[1]()
            return FakeResult("Three lines are above the range.")

        return agent

    out = cost_agent.handle(
        {"plan": PLAN, "quote": QUOTE, "question": "Is this quote fair?"}, factory
    )
    assert len(seen["tools"]) == 2
    assert seen["quote"]["quote_check"] == out["quote_check"]
    assert seen["quote"]["counter_offer"] == out["counter_offer"]
    assert out["answer"] == "Three lines are above the range."


@pytest.mark.parametrize(
    "payload",
    [
        {"plan": PLAN, "quote": "not an object"},
        {"plan": PLAN, "quote": {"lines": []}},
        {"plan": PLAN, "quote": QUOTE, "city": ""},
        {"plan": PLAN, "quote": QUOTE, "city": "x" * 61},
    ],
)
def test_bad_quote_payloads_are_rejected(payload):
    out = cost_agent.handle(payload, must_not_build)
    assert out["error"]["code"] == "bad_request"


def test_quote_in_a_city_without_rates_flags_nothing():
    out = cost_agent.handle({"plan": PLAN, "quote": QUOTE, "city": "Pune"}, must_not_build)
    assert out["counter_offer"] is None
    assert all(c["status"] != "above_range" for c in out["quote_check"]["lines"])
