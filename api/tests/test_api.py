"""Tests for the API, the agent clients, and the full FastAPI -> agent runtime path."""

from __future__ import annotations

import io
import json
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace

import boto3
import pytest
import uvicorn
from botocore.response import StreamingBody
from botocore.stub import ANY, Stubber
from fastapi.testclient import TestClient

from agents.orchestrator import hello_agent
from api import agent_client, main
from api.agent_client import AgentCallError, AgentCoreClient, LocalAgentClient

ARN = "arn:aws:bedrock-agentcore:ap-south-1:123456789012:runtime/hello-test"


def error_of(resp) -> dict:
    body = resp.json()
    assert set(body) == {"error"}
    assert set(body["error"]) == {"code", "message", "retryable"}
    return body["error"]


class FakeClient:
    def __init__(self, result=None, exc: Exception | None = None) -> None:
        self.result = (
            result if result is not None else {"reply": "hi", "usage": {"total_tokens": 3}}
        )
        self.exc = exc
        self.payloads: list[dict] = []

    def invoke(self, payload):
        self.payloads.append(payload)
        if self.exc:
            raise self.exc
        return self.result


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setenv("NAKSHA_ENABLE_SMOKE", "1")
    return TestClient(main.app)


# ---------------------------------------------------------------------------
# API


def test_health():
    assert TestClient(main.app).get("/health").json() == {"status": "ok"}


def test_smoke_is_disabled_by_default(monkeypatch):
    monkeypatch.delenv("NAKSHA_ENABLE_SMOKE", raising=False)
    monkeypatch.setattr(main, "hello_client_provider", lambda: pytest.fail("must not build"))
    resp = TestClient(main.app).post("/internal/smoke/hello", json={"prompt": "hi"})
    assert resp.status_code == 404
    assert error_of(resp)["code"] == "not_found"


def test_smoke_returns_reply_usage_and_latency(api, monkeypatch):
    fake = FakeClient({"reply": "hello", "usage": {"total_tokens": 30}, "model_id": "m"})
    monkeypatch.setattr(main, "hello_client_provider", lambda: fake)
    resp = api.post("/internal/smoke/hello", json={"prompt": "hi"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["reply"] == "hello" and body["usage"] == {"total_tokens": 30}
    assert body["model_id"] == "m"
    assert isinstance(body["latency_ms"], float) and body["latency_ms"] >= 0
    assert fake.payloads == [{"prompt": "hi"}]


def test_unreachable_agent_is_a_retryable_502(api, monkeypatch):
    monkeypatch.setattr(main, "hello_client_provider", lambda: FakeClient(exc=AgentCallError("x")))
    resp = api.post("/internal/smoke/hello", json={"prompt": "hi"})
    assert resp.status_code == 502
    assert error_of(resp) == {"code": "agent_unavailable", "message": "x", "retryable": True}


def test_agent_error_is_passed_on(api, monkeypatch):
    err = {"error": {"code": "bad_request", "message": "nope", "retryable": False}}
    monkeypatch.setattr(main, "hello_client_provider", lambda: FakeClient(err))
    resp = api.post("/internal/smoke/hello", json={"prompt": "hi"})
    assert resp.status_code == 502
    assert error_of(resp)["code"] == "bad_request"


def test_misconfigured_agent_url_is_a_500_with_the_error_shape(api, monkeypatch):
    monkeypatch.delenv("HELLO_AGENT_RUNTIME_ARN", raising=False)
    monkeypatch.setenv("HELLO_AGENT_URL", "http://evil.example.com")
    resp = api.post("/internal/smoke/hello", json={"prompt": "hi"})
    assert resp.status_code == 500
    assert error_of(resp)["code"] == "misconfigured"


@pytest.mark.parametrize("body", [{}, {"prompt": ""}, {"prompt": "x" * 2001}, {"prompt": 3}])
def test_invalid_requests_use_the_contract_error_shape(api, body):
    resp = api.post("/internal/smoke/hello", json=body)
    assert resp.status_code == 422
    assert error_of(resp)["code"] == "validation_error"


def test_unknown_route_uses_the_contract_error_shape():
    resp = TestClient(main.app).get("/nope")
    assert resp.status_code == 404
    assert error_of(resp)["code"] == "not_found"


# ---------------------------------------------------------------------------
# AgentCoreClient (botocore Stubber validates the real API parameter rules)


def stubbed_boto():
    client = boto3.client(
        "bedrock-agentcore",
        region_name="ap-south-1",
        aws_access_key_id="testing",
        aws_secret_access_key="testing",  # noqa: S106 - fake credentials for the stubber
    )
    return client, Stubber(client)


def test_agentcore_client_sends_a_valid_request_and_decodes_the_reply():
    client, stub = stubbed_boto()
    raw = json.dumps({"reply": "hi"}).encode()
    stub.add_response(
        "invoke_agent_runtime",
        {"response": StreamingBody(io.BytesIO(raw), len(raw)), "contentType": "application/json"},
        expected_params={
            "agentRuntimeArn": ARN,
            "runtimeSessionId": ANY,
            "payload": json.dumps({"prompt": "hello"}).encode(),
            "contentType": "application/json",
            "accept": "application/json",
        },
    )
    with stub:
        assert AgentCoreClient(ARN, client).invoke({"prompt": "hello"}) == {"reply": "hi"}
    stub.assert_no_pending_responses()


def test_agentcore_client_wraps_aws_errors():
    client, stub = stubbed_boto()
    stub.add_client_error("invoke_agent_runtime", service_error_code="ThrottlingException")
    with stub, pytest.raises(AgentCallError, match="invocation failed: ThrottlingException"):
        AgentCoreClient(ARN, client).invoke({"prompt": "hello"})


def test_agentcore_client_rejects_non_json_reply():
    fake = SimpleNamespace(
        invoke_agent_runtime=lambda **_: {"response": io.BytesIO(b"<html>oops</html>")}
    )
    with pytest.raises(AgentCallError, match="invalid JSON"):
        AgentCoreClient(ARN, fake).invoke({"prompt": "hello"})


def test_session_ids_are_unique_and_long_enough():
    seen = []
    fake = SimpleNamespace(
        invoke_agent_runtime=lambda **kw: (
            seen.append(kw["runtimeSessionId"]) or {"response": io.BytesIO(b"{}")}
        )
    )
    c = AgentCoreClient(ARN, fake)
    c.invoke({"prompt": "a"})
    c.invoke({"prompt": "b"})
    assert len(set(seen)) == 2 and all(len(s) >= 33 for s in seen)


# ---------------------------------------------------------------------------
# LocalAgentClient


def test_local_client_refuses_non_localhost():
    with pytest.raises(ValueError):
        LocalAgentClient("http://10.0.0.5:8080")


def test_local_client_reports_connection_failure():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]  # nothing listens here once the socket closes
    with pytest.raises(AgentCallError):
        LocalAgentClient(f"http://127.0.0.1:{port}", timeout_s=2).invoke({"prompt": "x"})


def test_local_client_rejects_non_object_json():
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802 - http.server API
            self.rfile.read(int(self.headers["Content-Length"]))  # read it, or Windows resets
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"[1, 2]")

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with pytest.raises(AgentCallError, match="not an object"):
            LocalAgentClient(f"http://127.0.0.1:{server.server_port}").invoke({"prompt": "x"})
    finally:
        server.shutdown()


# ---------------------------------------------------------------------------
# End to end: FastAPI -> HTTP -> AgentCore runtime app (fake model) -> back


class FakeResult:
    metrics = SimpleNamespace(
        accumulated_usage={"inputTokens": 12, "outputTokens": 5, "totalTokens": 17}
    )

    def __str__(self) -> str:
        return "Namaste from the agent."


def test_end_to_end_api_to_agentcore_app(api, monkeypatch):
    monkeypatch.setattr(hello_agent, "agent_factory", lambda: lambda prompt: FakeResult())
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(
        uvicorn.Config(hello_agent.app, host="127.0.0.1", port=port, log_level="warning")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        deadline = time.time() + 10
        while not server.started and time.time() < deadline:
            time.sleep(0.05)
        assert server.started, "agent runtime did not start"

        monkeypatch.delenv("HELLO_AGENT_RUNTIME_ARN", raising=False)
        monkeypatch.setenv("HELLO_AGENT_URL", f"http://127.0.0.1:{port}")
        resp = api.post("/internal/smoke/hello", json={"prompt": "hello"})
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["reply"] == "Namaste from the agent."
        assert body["usage"] == {"input_tokens": 12, "output_tokens": 5, "total_tokens": 17}
        assert body["latency_ms"] > 0
    finally:
        server.should_exit = True
        thread.join(timeout=10)


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost.evil.com",
        "http://127.0.0.1.evil.com",
        "http://localhost@evil.com",
        "http://user:pw@localhost:8080",
        "https://localhost:8080",
        "http://localhost:8080?x=1",
        "http://localhost:99999",
        "ftp://localhost",
    ],
)
def test_local_client_url_guard(url):
    with pytest.raises(ValueError):
        LocalAgentClient(url)


@pytest.mark.parametrize(
    "url", ["http://localhost:8080", "http://127.0.0.1:9", "http://[::1]:8080/"]
)
def test_local_client_accepts_local_urls(url):
    assert LocalAgentClient(url).url.endswith("/invocations")


def _serve_once(handler_cls):
    server = HTTPServer(("127.0.0.1", 0), handler_cls)
    thread = threading.Thread(target=server.handle_request, daemon=True)
    thread.start()
    return server, thread


def test_local_client_does_not_follow_redirects():
    class Redirect(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            self.rfile.read(int(self.headers["Content-Length"]))
            self.send_response(307)
            self.send_header("Location", "http://example.com/invocations")
            self.end_headers()

        def log_message(self, *args):
            pass

    server, thread = _serve_once(Redirect)
    try:
        with pytest.raises(AgentCallError):
            LocalAgentClient(f"http://127.0.0.1:{server.server_port}").invoke({"brief": "x"})
    finally:
        thread.join(timeout=5)
        server.server_close()


def test_local_client_refuses_huge_replies():
    class Huge(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            self.rfile.read(int(self.headers["Content-Length"]))  # read it, or Windows resets
            body = b'{"pad": "' + b"x" * (3 * 1024 * 1024) + b'"}'
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server, thread = _serve_once(Huge)
    try:
        with pytest.raises(AgentCallError, match="2 MB"):
            LocalAgentClient(f"http://127.0.0.1:{server.server_port}").invoke({"brief": "x"})
    finally:
        thread.join(timeout=5)
        server.server_close()


def test_agentcore_client_refuses_huge_replies():
    big = b"x" * (3 * 1024 * 1024)
    fake = SimpleNamespace(
        invoke_agent_runtime=lambda **_: {"response": StreamingBody(io.BytesIO(big), len(big))}
    )
    with pytest.raises(AgentCallError, match="2 MB"):
        AgentCoreClient(ARN, fake).invoke({"brief": "x"})


def test_agentcore_client_waits_long_enough_and_never_retries():
    client = AgentCoreClient.from_env(ARN, "ap-south-1").client
    config = client.meta.config
    assert config.read_timeout == agent_client.AGENT_TIMEOUT_S >= 300
    assert config.retries["total_max_attempts"] == 1


def test_local_client_uses_the_same_timeout():
    assert LocalAgentClient("http://localhost:8080").timeout_s == agent_client.AGENT_TIMEOUT_S
