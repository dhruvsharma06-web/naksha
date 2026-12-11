"""Test helpers: a scripted Strands model, so agent loops run offline without Bedrock."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

from strands.models.model import Model


class ScriptedModel(Model):
    """Replays a fixed list of turns through the real Strands agent loop.

    Each turn is ``{"tool": name, "input": {...}}`` (the model calls a tool) or
    ``{"text": "..."}`` (the model answers). Every request the agent makes is recorded in
    ``self.requests`` (tool names offered, messages, system prompt) for assertions.
    """

    def __init__(self, turns: list[dict[str, Any]], model_id: str = "scripted") -> None:
        self.turns = list(turns)
        self.model_id = model_id
        self.requests: list[dict[str, Any]] = []

    def get_config(self) -> dict[str, Any]:
        return {"model_id": self.model_id}

    def update_config(self, **model_config: Any) -> None:
        return None

    async def structured_output(self, *args: Any, **kwargs: Any) -> AsyncIterator[Any]:
        raise NotImplementedError("ScriptedModel does not do structured output")
        yield  # pragma: no cover

    async def stream(
        self,
        messages: list[Any],
        tool_specs: list[Any] | None = None,
        system_prompt: str | None = None,
        **kwargs: Any,
    ) -> AsyncIterator[dict[str, Any]]:
        self.requests.append(
            {
                "tools": [spec["name"] for spec in tool_specs or []],
                "messages": json.loads(json.dumps(messages, default=str)),
                "system_prompt": system_prompt,
            }
        )
        if not self.turns:
            raise AssertionError("ScriptedModel ran out of turns")
        turn = self.turns.pop(0)
        yield {"messageStart": {"role": "assistant"}}
        if "tool" in turn:
            n = len(self.requests)
            start = {"toolUse": {"toolUseId": f"tool_{n}", "name": turn["tool"]}}
            yield {"contentBlockStart": {"start": start}}
            delta = {"toolUse": {"input": json.dumps(turn.get("input", {}))}}
            yield {"contentBlockDelta": {"delta": delta}}
            yield {"contentBlockStop": {}}
            yield {"messageStop": {"stopReason": "tool_use"}}
        else:
            yield {"contentBlockDelta": {"delta": {"text": turn["text"]}}}
            yield {"contentBlockStop": {}}
            yield {"messageStop": {"stopReason": "end_turn"}}
        usage = {"inputTokens": 10, "outputTokens": 5, "totalTokens": 15}
        yield {"metadata": {"usage": usage, "metrics": {"latencyMs": 1}}}
