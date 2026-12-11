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
from urllib.parse import urlsplit

MAX_REPLY_BYTES = 2 * 1024 * 1024
# A design is two model calls at most (first try plus one retry), each up to a few minutes'
# worth of output. Calls are never retried here: a retry would run (and pay for) the whole
# design again; the job fails and the user can try again.
AGENT_TIMEOUT_S = 300.0
LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


class AgentCallError(Exception):
    """The agent could not be reached or returned something unusable."""


class AgentClient(Protocol):
    def invoke(self, payload: dict[str, Any]) -> dict[str, Any]: ...


def _read_capped(stream: Any) -> bytes:
    """Read at most MAX_REPLY_BYTES; a longer reply is refused, not truncated."""
    raw = stream.read(MAX_REPLY_BYTES + 1)
    if len(raw) > MAX_REPLY_BYTES:
        raise AgentCallError("agent reply is larger than 2 MB")
    return raw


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
        from botocore.config import Config

        config = Config(
            connect_timeout=10,
            read_timeout=AGENT_TIMEOUT_S,
            retries={"total_max_attempts": 1, "mode": "standard"},  # no retries
        )
        return cls(
            runtime_arn, boto3.client("bedrock-agentcore", region_name=region, config=config)
        )

    def invoke(self, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            resp = self.client.invoke_agent_runtime(
                agentRuntimeArn=self.runtime_arn,
                runtimeSessionId=str(uuid.uuid4()),  # 36 chars; the API needs at least 33
                payload=json.dumps(payload).encode("utf-8"),
                contentType="application/json",
                accept="application/json",
            )
            raw = _read_capped(resp["response"])
        except AgentCallError:
            raise
        except Exception as exc:  # botocore raises many types; all mean the call failed
            raise AgentCallError(f"AgentCore invocation failed: {type(exc).__name__}") from exc
        return _decode(raw)


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None  # a redirect becomes an HTTPError instead of leaving localhost


_local_opener = urllib.request.build_opener(_NoRedirects)


def check_local_url(base_url: str) -> str:
    """``base_url`` if it is plain http on this machine, else ValueError."""
    try:
        parts = urlsplit(base_url)
        port = parts.port
    except ValueError as exc:
        raise ValueError("LocalAgentClient only talks to localhost") from exc
    if (
        parts.scheme != "http"
        or parts.hostname not in LOCAL_HOSTS
        or parts.username is not None
        or parts.password is not None
        or parts.query
        or parts.fragment
        or port == 0
    ):
        raise ValueError("LocalAgentClient only talks to localhost")
    return base_url


class LocalAgentClient:
    def __init__(self, base_url: str, timeout_s: float = AGENT_TIMEOUT_S) -> None:
        self.url = check_local_url(base_url).rstrip("/") + "/invocations"
        self.timeout_s = timeout_s

    def invoke(self, payload: dict[str, Any]) -> dict[str, Any]:
        req = urllib.request.Request(  # noqa: S310 - URL is checked to be localhost above
            self.url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with _local_opener.open(req, timeout=self.timeout_s) as resp:
                raw = _read_capped(resp)
        except OSError as exc:
            raise AgentCallError(f"local agent call failed: {exc}") from exc
        return _decode(raw)
