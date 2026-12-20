"""Naksha API (FastAPI).

Contract endpoints (contracts/openapi.yaml) live in api/routes.py and the job WebSocket in
api/ws.py. In Stage 1 they are served from fixtures; every such response carries the header
``X-Naksha-Data-Source: fixture``. They need a Cognito ID token, or a
``dev-<user>`` token in local development (see api/auth.py).

Operational endpoints:
- ``GET /health``: liveness for the load balancer.
- ``POST /internal/smoke/hello``: S0.5 smoke test that calls the hello-world agent and reports
  latency and token usage. Disabled (404) unless ``NAKSHA_ENABLE_SMOKE=1``. It is not part of
  the public contract and must stay disabled in production.

Which agent the smoke test calls:
- ``HELLO_AGENT_RUNTIME_ARN`` set: the agent deployed on AgentCore Runtime.
- otherwise ``HELLO_AGENT_URL`` (default http://localhost:8080): a locally running agent.

Run: ``NAKSHA_ENV=local NAKSHA_DEV_AUTH=1 uv run uvicorn api.main:app --port 8000``
"""

from __future__ import annotations

import json
import logging
import os
import time
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from starlette.datastructures import MutableHeaders
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from api import routes, ws
from api.agent_client import AgentCallError, AgentClient, AgentCoreClient, LocalAgentClient
from api.errors import ApiError, error_response
from api.jobs import JobHub
from api.store import Store

log = logging.getLogger("naksha.api")

DATA_SOURCE_HEADER = "X-Naksha-Data-Source"
_OPERATIONAL_PATHS = ("/health", "/internal/smoke/")
MAX_BODY_BYTES = 64 * 1024
_LARGE_BODY_PATHS = ("/internal/stub/uploads/",)  # has its own 10 MB limit


class BodySizeLimit:
    """Refuses request bodies over MAX_BODY_BYTES before anything reads or parses them."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"].startswith(_LARGE_BODY_PATHS):
            await self.app(scope, receive, send)
            return
        for name, value in scope.get("headers", []):
            if name == b"content-length" and (not value.isdigit() or int(value) > MAX_BODY_BYTES):
                await _too_large(send)
                return
        received = 0
        responded = False

        async def limited_receive() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > MAX_BODY_BYTES:
                    raise _BodyTooLarge
            return message

        async def tracking_send(message: Message) -> None:
            nonlocal responded
            if message["type"] == "http.response.start":
                responded = True
            await send(message)

        try:
            await self.app(scope, limited_receive, tracking_send)
        except _BodyTooLarge:
            if not responded:
                await _too_large(send)


class _BodyTooLarge(Exception):
    pass


async def _too_large(send: Send) -> None:
    body = json.dumps(
        {"error": {"code": "too_large", "message": "request body is too large", "retryable": False}}
    ).encode()
    await send(
        {
            "type": "http.response.start",
            "status": 413,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode()),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})


class DataSourceHeader:
    """Marks every contract response with where its data came from.

    ``fixture`` (sample data) by default; a route that mixes sources lists them all, sorted
    and comma-separated, e.g. ``fixture, model`` for a model-made plan with sample findings.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"].startswith(_OPERATIONAL_PATHS):
            await self.app(scope, receive, send)
            return

        async def send_with_header(message: Message) -> None:
            if message["type"] == "http.response.start":
                # A route may name several sources (request.state.data_sources).
                sources = scope.get("state", {}).get("data_sources")
                source = ", ".join(sorted(sources or {scope["app"].state.store.data_source}))
                MutableHeaders(scope=message).append(DATA_SOURCE_HEADER, source)
            await send(message)

        await self.app(scope, receive, send_with_header)


def cors_origins() -> list[str]:
    raw = os.environ.get("NAKSHA_CORS_ORIGINS", "")
    return [o.strip() for o in raw.split(",") if o.strip()]


# The contract lives in contracts/openapi.yaml; the generated docs would drift from it.
app = FastAPI(title="Naksha API", version="0.1.0", docs_url=None, redoc_url=None, openapi_url=None)
app.state.store = Store()
app.state.hub = JobHub()
app.state.ws_connections = ws.Connections()
app.include_router(routes.router)
app.include_router(ws.router)
app.add_middleware(DataSourceHeader)
app.add_middleware(BodySizeLimit)
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins(),
    allow_methods=["GET", "POST", "PUT"],
    allow_headers=["Authorization", "Content-Type"],
    expose_headers=[DATA_SOURCE_HEADER],
)


@app.exception_handler(Exception)
async def _unexpected_error(_: Request, exc: Exception) -> JSONResponse:
    log.error("unhandled error", exc_info=exc)
    return error_response(500, "internal", "internal server error", True)


@app.exception_handler(ApiError)
async def _api_error(_: Request, exc: ApiError) -> JSONResponse:
    return error_response(exc.status, exc.code, exc.message, exc.retryable)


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
