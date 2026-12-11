"""S0.5 hello-world agent: proves the Strands-on-AgentCore path works end to end.

Run locally (needs AWS credentials with Bedrock access and a model id):

    ORCHESTRATOR_MODEL_ID=<bedrock model id> AWS_REGION=ap-south-1 \
        uv run python -m agents.orchestrator.hello_agent

That serves the AgentCore Runtime contract on http://localhost:8080:
``POST /invocations`` with ``{"prompt": "..."}`` and ``GET /ping``.

Response: ``{"reply": str, "usage": {"input_tokens", "output_tokens", "total_tokens"},
"model_id": str}`` or, for bad input, ``{"error": {"code", "message", "retryable"}}``.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from typing import Any

from bedrock_agentcore.runtime import BedrockAgentCoreApp
from strands import Agent
from strands.models import BedrockModel

SYSTEM_PROMPT = (
    "You are the smoke-test agent for Naksha, a home design and construction assistant. "
    "Reply to the user in one short, friendly sentence."
)
MAX_PROMPT_CHARS = 2000
DEFAULT_REGION = "ap-south-1"

app = BedrockAgentCoreApp()


def build_agent() -> Agent:
    """Build the real agent. The model id comes from the environment, never from code."""
    model_id = os.environ.get("ORCHESTRATOR_MODEL_ID", "").strip()
    if not model_id:
        raise RuntimeError("ORCHESTRATOR_MODEL_ID is not set")
    region = os.environ.get("AWS_REGION", DEFAULT_REGION)
    model = BedrockModel(model_id=model_id, region_name=region)
    return Agent(model=model, system_prompt=SYSTEM_PROMPT, callback_handler=None)


def _error(code: str, message: str, retryable: bool = False) -> dict[str, Any]:
    return {"error": {"code": code, "message": message, "retryable": retryable}}


def handle(payload: Any, agent_factory: Callable[[], Any] = build_agent) -> dict[str, Any]:
    """Validate the payload, run the agent once, and return its reply with token usage."""
    prompt = payload.get("prompt") if isinstance(payload, dict) else None
    if not isinstance(prompt, str) or not prompt.strip():
        return _error("bad_request", "payload.prompt must be a non-empty string")
    if len(prompt) > MAX_PROMPT_CHARS:
        return _error("bad_request", f"payload.prompt is longer than {MAX_PROMPT_CHARS} characters")

    agent = agent_factory()
    result = agent(prompt)
    usage = result.metrics.accumulated_usage
    return {
        "reply": str(result).strip(),
        "usage": {
            "input_tokens": usage.get("inputTokens", 0),
            "output_tokens": usage.get("outputTokens", 0),
            "total_tokens": usage.get("totalTokens", 0),
        },
        "model_id": getattr(getattr(agent, "model", None), "config", {}).get("model_id", "unknown"),
    }


# Tests replace this to run without AWS.
agent_factory: Callable[[], Any] = build_agent


@app.entrypoint
def invoke(payload: Any) -> dict[str, Any]:
    return handle(payload, agent_factory)


if __name__ == "__main__":
    app.run()
