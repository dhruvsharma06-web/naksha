"""Valuation agent tests. No AWS calls: the model is replaced by a fake that calls the tool."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from agents.valuation import agent as valuation_agent
from agents.valuation import sample

FIXTURES = Path(__file__).resolve().parents[3] / "fixtures"
PLAN = json.loads((FIXTURES / "plan_2bhk.json").read_text(encoding="utf-8"))
LISTINGS = json.loads((FIXTURES / "listings_sample.json").read_text(encoding="utf-8"))["listings"]


class FakeResult:
    def __init__(self, text: str) -> None:
        self.text = text
        self.metrics = SimpleNamespace(
            accumulated_usage={"inputTokens": 100, "outputTokens": 30, "totalTokens": 130}
        )

    def __str__(self) -> str:
        return self.text


def fake_factory(seen: dict):
    def factory(tools):
        seen["tools"] = tools

        def agent(question):
            seen["tool_output"] = tools[0]()
            return FakeResult("Rent is likely Rs 36,332 to Rs 45,207 a month.")

        return agent

    return factory


def must_not_build(_tools):
    raise AssertionError("no question: the model must not be built")


def test_no_question_values_the_design_without_a_model():
    out = valuation_agent.handle(
        {"plan": PLAN, "listings": LISTINGS, "locality": "Sample Nagar (fictional)"},
        must_not_build,
    )
    assert out["rent"]["available"] and out["sale"]["available"]
    assert out["rent"]["low_inr"] < out["rent"]["middle_inr"] < out["rent"]["high_inr"]
    assert out["rent"]["basis"]["sources"] == ["Sample listings made up for the demo"]
    assert out["rejected_listings"] == []
    assert any("no licensed" in n for n in out["notes"])


def test_question_runs_the_agent_with_the_tool():
    seen: dict = {}
    out = valuation_agent.handle(
        {"plan": PLAN, "listings": LISTINGS, "question": "What rent can I expect?"},
        fake_factory(seen),
    )
    assert out["answer"].startswith("Rent is likely")
    assert seen["tool_output"]["rent"] == out["rent"]
    assert out["usage"]["total_tokens"] == 130


def test_no_listings_gives_reasons_not_numbers():
    out = valuation_agent.handle({"plan": PLAN, "listings": []}, must_not_build)
    assert out["rent"]["available"] is False
    assert out["sale"]["available"] is False
    assert all(o["available"] is False for o in out["options"])


@pytest.mark.parametrize(
    "payload",
    [
        None,
        {},
        {"plan": "x"},
        {"plan": PLAN},  # listings missing
        {"plan": PLAN, "listings": {}},
        {"plan": PLAN, "listings": [], "question": " "},
        {"plan": PLAN, "listings": [], "locality": 5},
        {"plan": PLAN, "listings": [], "locality": "x" * 121},
    ],
)
def test_bad_payloads_are_rejected_without_a_model(payload):
    out = valuation_agent.handle(payload, must_not_build)
    assert out["error"]["code"] == "bad_request"


def test_invalid_plan_is_reported():
    bad = {**PLAN, "floors": "nope"}
    out = valuation_agent.handle({"plan": bad, "listings": []}, must_not_build)
    assert out["error"]["code"] == "plan_invalid"


def test_model_failure_keeps_the_numbers(caplog):
    def broken(_tools):
        raise RuntimeError("VALUATION_MODEL_ID is not set")

    out = valuation_agent.handle({"plan": PLAN, "listings": LISTINGS, "question": "Rent?"}, broken)
    assert out["answer_error"]["code"] == "model_not_configured"
    assert out["rent"]["available"]


def test_build_agent_requires_model_id(monkeypatch):
    monkeypatch.delenv("VALUATION_MODEL_ID", raising=False)
    with pytest.raises(RuntimeError):
        valuation_agent.build_agent([])


def test_valuation_sample_is_current_output_of_the_code():
    current = (FIXTURES / "valuation_sample.json").read_text(encoding="utf-8")
    assert current == sample.render(sample.build_sample())


def test_sample_listings_are_marked_as_made_up():
    data = json.loads((FIXTURES / "listings_sample.json").read_text(encoding="utf-8"))
    assert data["_note"].startswith("SAMPLE DATA")
    assert {x["source"] for x in data["listings"]} == {"Sample listings made up for the demo"}
