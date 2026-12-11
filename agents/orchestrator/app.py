"""AgentCore Runtime app for the orchestrator (``POST /invocations``, ``GET /ping``).

Run locally (needs AWS credentials with Bedrock access):

    ORCHESTRATOR_MODEL_ID=<bedrock model id> uv run python -m agents.orchestrator.app
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from bedrock_agentcore.runtime import BedrockAgentCoreApp
from strands import Agent

from agents.orchestrator.orchestrator import build_orchestrator, handle

app = BedrockAgentCoreApp()

# Tests replace this to run without AWS.
agent_factory: Callable[[], Agent] = build_orchestrator


@app.entrypoint
def invoke(payload: Any) -> dict[str, Any]:
    return handle(payload, agent_factory)


if __name__ == "__main__":
    app.run()
