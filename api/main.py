"""Naksha API (FastAPI).

Stage 0 only has the operational endpoints below; the contract endpoints from
contracts/openapi.yaml arrive in Stage 1.

- ``GET /health``: liveness for the load balancer.
- ``POST /internal/smoke/hello``: S0.5 smoke test that calls the hello-world agent and reports
  latency and token usage. Disabled (404) unless ``NAKSHA_ENABLE_SMOKE=1``. It is not part of
  the public contract and must stay disabled in production.

Which agent the smoke test calls:
- ``HELLO_AGENT_RUNTIME_ARN`` set: the agent deployed on AgentCore Runtime.
- otherwise ``HELLO_AGENT_URL`` (default http://localhost:8080): a locally running agent.

Run: ``NAKSHA_ENABLE_SMOKE=1 uv run uvicorn api.main:app --port 8000``
"""

from __future__ import annotations

import os
import time
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from starlette.exceptions import HTTPException as StarletteHTTPException

from api.agent_client import AgentCallError, AgentClient, AgentCoreClient, LocalAgentClient

app = FastAPI(title="Naksha API", version="0.1.0")


def error_response(status: int, code: str, message: str, retryable: bool) -> JSONResponse:
    """The contract's error shape: {error: {code, message, retryable}}."""
    return JSONResponse(
        status_code=status,
        content={"error": {"code": code, "message": message, "retryable": retryable}},
    )


@app.exception_handler(RequestValidationError)
async def _validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
    fields = ", ".join(".".join(str(p) for p in e.get("loc", ())) for e in exc.errors())
    return error_response(422, "validation_error", f"invalid request: {fields}", False)


@app.exception_handler(StarletteHTTPException)
async def _http_error(_: Request, exc: StarletteHTTPException) -> JSONResponse:
    code = "not_found" if exc.status_code == 404 else f"http_{exc.status_code}"
    return error_response(exc.status_code, code, str(exc.detail), exc.status_code >= 500)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


class HelloRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=2000)


def get_hello_client() -> AgentClient:
    arn = os.environ.get("HELLO_AGENT_RUNTIME_ARN", "").strip()
    if arn:
        return AgentCoreClient.from_env(arn, os.environ.get("AWS_REGION", "ap-south-1"))
    return LocalAgentClient(os.environ.get("HELLO_AGENT_URL", "http://localhost:8080"))


def smoke_enabled() -> bool:
    return os.environ.get("NAKSHA_ENABLE_SMOKE") == "1"


# Tests replace this to run without an agent.
hello_client_provider = get_hello_client


@app.post("/internal/smoke/hello", include_in_schema=False, response_model=None)
def smoke_hello(body: HelloRequest) -> dict[str, Any] | JSONResponse:
    if not smoke_enabled():
        return error_response(404, "not_found", "Not Found", False)
    started = time.perf_counter()
    try:
        client = hello_client_provider()
        result = client.invoke({"prompt": body.prompt})
    except ValueError as exc:  # misconfiguration, e.g. a non-localhost HELLO_AGENT_URL
        return error_response(500, "misconfigured", str(exc), False)
    except AgentCallError as exc:
        return error_response(502, "agent_unavailable", str(exc), True)
    latency_ms = round((time.perf_counter() - started) * 1000, 1)
    if "error" in result:
        err = result["error"] if isinstance(result["error"], dict) else {}
        return error_response(
            502,
            str(err.get("code", "agent_error")),
            str(err.get("message", "agent returned an error")),
            bool(err.get("retryable", False)),
        )
    return {
        "reply": result.get("reply", ""),
        "usage": result.get("usage", {}),
        "model_id": result.get("model_id", "unknown"),
        "latency_ms": latency_ms,
    }
