"""Clients the API uses to call agents.

- ``AgentCoreClient`` calls an agent deployed on Amazon Bedrock AgentCore Runtime.
- ``LocalAgentClient`` calls an agent running locally
  (``python -m agents.orchestrator.hello_agent``)
  on the same HTTP contract, for development without a deployment.
"""

from __future__ import annotations

import json
import urllib.request
import uuid
from typing import Any, Protocol


class AgentCallError(Exception):
    """The agent could not be reached or returned something unusable."""


class AgentClient(Protocol):
    def invoke(self, payload: dict[str, Any]) -> dict[str, Any]: ...


def _decode(raw: bytes) -> dict[str, Any]:
    try:
        data = json.loads(raw)
    except (ValueError, UnicodeDecodeError) as exc:
        raise AgentCallError(f"agent returned invalid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise AgentCallError("agent returned JSON that is not an object")
    return data


class AgentCoreClient:
    def __init__(self, runtime_arn: str, boto_client: Any) -> None:
        self.runtime_arn = runtime_arn
        self.client = boto_client

    @classmethod
    def from_env(cls, runtime_arn: str, region: str) -> AgentCoreClient:
        import boto3  # imported here so tests and local runs do not need AWS config

        return cls(runtime_arn, boto3.client("bedrock-agentcore", region_name=region))

    def invoke(self, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            resp = self.client.invoke_agent_runtime(
                agentRuntimeArn=self.runtime_arn,
                runtimeSessionId=str(uuid.uuid4()),  # 36 chars; the API needs at least 33
                payload=json.dumps(payload).encode("utf-8"),
                contentType="application/json",
                accept="application/json",
            )
            raw = resp["response"].read()
        except Exception as exc:  # botocore raises many types; all mean the call failed
            raise AgentCallError(f"AgentCore invocation failed: {type(exc).__name__}") from exc
        return _decode(raw)


class LocalAgentClient:
    def __init__(self, base_url: str, timeout_s: float = 60.0) -> None:
        if not base_url.startswith(("http://localhost", "http://127.0.0.1")):
            raise ValueError("LocalAgentClient only talks to localhost")
        self.url = base_url.rstrip("/") + "/invocations"
        self.timeout_s = timeout_s

    def invoke(self, payload: dict[str, Any]) -> dict[str, Any]:
        req = urllib.request.Request(  # noqa: S310 - URL is checked to be localhost above
            self.url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:  # noqa: S310
                raw = resp.read()
        except OSError as exc:
            raise AgentCallError(f"local agent call failed: {exc}") from exc
        return _decode(raw)
