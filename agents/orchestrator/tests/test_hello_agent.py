"""Tests for the S0.5 hello-world agent. No AWS calls: the model is replaced by a fake."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from starlette.testclient import TestClient

from agents.orchestrator import hello_agent


class FakeResult:
    def __init__(self, text: str) -> None:
        self.text = text
        self.metrics = SimpleNamespace(
            accumulated_usage={"inputTokens": 21, "outputTokens": 9, "totalTokens": 30}
        )

    def __str__(self) -> str:
        return self.text + "\n"


def fake_factory(reply: str = "Namaste! Naksha is ready."):
    calls: list[str] = []

    def agent(prompt: str) -> FakeResult:
        calls.append(prompt)
        return FakeResult(reply)

    agent.calls = calls  # type: ignore[attr-defined]
    return lambda: agent


def test_handle_returns_reply_and_usage():
    out = hello_agent.handle({"prompt": "hello"}, fake_factory())
    assert out["reply"] == "Namaste! Naksha is ready."  # trailing newline stripped
    assert out["usage"] == {"input_tokens": 21, "output_tokens": 9, "total_tokens": 30}
    assert out["model_id"] == "unknown"


@pytest.mark.parametrize(
    "payload",
    [None, "hello", [], {}, {"prompt": ""}, {"prompt": "   "}, {"prompt": 5}],
)
def test_handle_rejects_bad_payloads_without_calling_the_model(payload):
    def must_not_build():
        raise AssertionError("the model must not be called for bad input")

    out = hello_agent.handle(payload, must_not_build)
    assert out["error"]["code"] == "bad_request"
    assert out["error"]["retryable"] is False


def test_handle_rejects_overlong_prompt():
    out = hello_agent.handle({"prompt": "x" * (hello_agent.MAX_PROMPT_CHARS + 1)}, fake_factory())
    assert out["error"]["code"] == "bad_request"


def test_build_agent_requires_model_id(monkeypatch):
    monkeypatch.delenv("ORCHESTRATOR_MODEL_ID", raising=False)
    with pytest.raises(RuntimeError, match="ORCHESTRATOR_MODEL_ID"):
        hello_agent.build_agent()


def test_build_agent_uses_env_model_and_region(monkeypatch):
    # Building a BedrockModel creates a boto3 client but makes no network call.
    monkeypatch.setenv("ORCHESTRATOR_MODEL_ID", "test-model-id")
    monkeypatch.setenv("AWS_REGION", "ap-south-1")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    agent = hello_agent.build_agent()
    assert agent.model.config["model_id"] == "test-model-id"
    assert agent.system_prompt == hello_agent.SYSTEM_PROMPT


def test_agentcore_runtime_contract(monkeypatch):
    """The app answers the AgentCore Runtime HTTP contract: GET /ping, POST /invocations."""
    monkeypatch.setattr(hello_agent, "agent_factory", fake_factory("hi there"))
    client = TestClient(hello_agent.app)

    assert client.get("/ping").status_code == 200

    resp = client.post("/invocations", json={"prompt": "hello"})
    assert resp.status_code == 200
    assert resp.json()["reply"] == "hi there"

    bad = client.post("/invocations", json={"nope": 1})
    assert bad.status_code == 200
    assert bad.json()["error"]["code"] == "bad_request"
