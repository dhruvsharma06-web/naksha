"""WebSocket for job updates: ``/ws``.

CONTRACT.md names the topic ``job/{job_id}`` but not the socket protocol. This is the
proposed protocol (see docs/contract-change-requests.md, CR-15):

Client -> server (JSON text frames):
    {"action": "auth", "token": "<bearer token>"}        first frame, within 10 s
    {"action": "subscribe", "topic": "job/<job_id>"}
    {"action": "unsubscribe", "topic": "job/<job_id>"}

Server -> client:
    {"ack": "auth"}                                       after a valid auth frame
    {"topic": "job/<job_id>", "data": <JobStatus>}        current status on subscribe, then
                                                          every change
    {"error": {code, message, retryable}, "topic"?: ...}  a refused frame; the socket stays open

The token goes in a frame rather than the URL so it does not end up in access logs. A bad or
missing auth frame closes the socket with code 4401, and so does the token expiring: a socket
lives until its token's expiry, and at most one hour; the client then reconnects with a fresh
token. Jobs of other users answer not_found.
Binary frames close with 1003, frames over 4096 characters with 1009, and connections over the
caps (500 in total, 10 per user) with 4429.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import time
from typing import Any

import anyio
from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from api.auth import Session, session_from_token
from api.errors import ApiError, error_body
from api.jobs import QUEUE_SIZE, JobHub
from api.store import Store

log = logging.getLogger("naksha.ws")

router = APIRouter()

AUTH_TIMEOUT_S = 10.0
MAX_FRAME_CHARS = 4096
MAX_SUBSCRIPTIONS = 100
MAX_CONNECTIONS = 500
MAX_CONNECTIONS_PER_USER = 10
MAX_SESSION_S = 3600.0
CLOSE_UNAUTHORIZED = 4401
CLOSE_TOO_MANY = 4429
CLOSE_UNSUPPORTED = 1003
CLOSE_TOO_BIG = 1009


class _Closed(Exception):
    """The client went away or sent a frame that ends the connection."""

    def __init__(self, code: int | None = None) -> None:
        self.code = code


class Connections:
    """Counts open sockets, overall and per signed-in user."""

    def __init__(self) -> None:
        self.total = 0
        self.per_user: dict[str, int] = {}


def _parse(frame: str) -> dict[str, Any] | None:
    try:
        data = json.loads(frame)
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def _error(code: str, message: str, topic: Any = None) -> dict[str, Any]:
    out: dict[str, Any] = {"error": error_body(code, message, False)}
    if isinstance(topic, str):
        out["topic"] = topic
    return out


async def _receive_text(websocket: WebSocket) -> str:
    """The next text frame. Binary frames, oversized frames and disconnects end the socket."""
    message = await websocket.receive()
    if message["type"] == "websocket.disconnect":
        raise _Closed()
    text = message.get("text")
    if text is None:
        raise _Closed(CLOSE_UNSUPPORTED)
    if len(text) > MAX_FRAME_CHARS:
        raise _Closed(CLOSE_TOO_BIG)
    return text


@router.websocket("/ws")
async def job_updates(websocket: WebSocket) -> None:
    store: Store = websocket.app.state.store
    hub: JobHub = websocket.app.state.hub
    conns: Connections = websocket.app.state.ws_connections
    if conns.total >= MAX_CONNECTIONS:
        await websocket.close(code=CLOSE_TOO_MANY)
        return
    conns.total += 1
    user: str | None = None
    try:
        await websocket.accept()
        session = await _authenticate(websocket)
        if session is None:
            return
        user = session.user
        if conns.per_user.get(user, 0) >= MAX_CONNECTIONS_PER_USER:
            await _send(websocket, _error("limit_reached", "too many open sockets for this user"))
            await _close(websocket, CLOSE_TOO_MANY)
            user = None
            return
        conns.per_user[user] = conns.per_user.get(user, 0) + 1
        await _serve(websocket, session, store, hub)
    finally:
        conns.total -= 1
        if user is not None:
            conns.per_user[user] -= 1
            if not conns.per_user[user]:
                del conns.per_user[user]


async def _authenticate(websocket: WebSocket) -> Session | None:
    """The session from the first frame, or None after closing the socket."""
    try:
        frame = await asyncio.wait_for(_receive_text(websocket), AUTH_TIMEOUT_S)
    except (TimeoutError, _Closed, WebSocketDisconnect):
        await _close(websocket, CLOSE_UNAUTHORIZED)
        return None
    message = _parse(frame)
    try:
        if message is None or message.get("action") != "auth":
            raise ApiError(401, "unauthorized", "first frame must be an auth frame")
        token = message.get("token")
        # Off the event loop: verifying may fetch the pool's keys over the network.
        session = await asyncio.to_thread(
            session_from_token, token if isinstance(token, str) else None
        )
    except ApiError as exc:
        await _send(websocket, {"error": exc.body()})
        await _close(websocket, CLOSE_UNAUTHORIZED)
        return None
    if not await _send(websocket, {"ack": "auth"}):
        return None
    return session


def _session_seconds(session: Session) -> float:
    """How long the socket may stay open: until the token expires, and at most MAX_SESSION_S."""
    if session.expires_at is None:
        return MAX_SESSION_S
    return min(MAX_SESSION_S, session.expires_at - time.time())


async def _serve(websocket: WebSocket, session: Session, store: Store, hub: JobHub) -> None:
    user = session.user
    outbox: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=QUEUE_SIZE)
    subscribed: set[str] = set()
    close_code: int | None = None

    # Reader and writer share one task group: whichever stops first (client gone, bad frame,
    # failed send) cancels the other, so a dead writer can never leave a live reader behind.
    async def reader(scope: anyio.CancelScope) -> None:
        nonlocal close_code
        try:
            while True:
                frame = await _receive_text(websocket)
                reply = _handle(_parse(frame), user, store, hub, outbox, subscribed)
                if reply is not None:
                    await outbox.put(reply)
        except _Closed as exc:
            close_code = exc.code
        except WebSocketDisconnect:
            pass
        finally:
            scope.cancel()

    async def writer(scope: anyio.CancelScope) -> None:
        nonlocal close_code
        try:
            while True:
                await websocket.send_json(await outbox.get())
        except Exception:
            log.info("websocket send failed; closing")
            close_code = close_code or 1011
        finally:
            scope.cancel()

    try:
        with anyio.move_on_after(max(0.0, _session_seconds(session))) as session_timer:
            async with anyio.create_task_group() as group:
                group.start_soon(reader, group.cancel_scope)
                group.start_soon(writer, group.cancel_scope)
        if session_timer.cancelled_caught:
            close_code = CLOSE_UNAUTHORIZED  # token expired: reconnect with a fresh one
        if close_code is not None:
            await _close(websocket, close_code)
    finally:
        for job_id in subscribed:
            hub.unsubscribe(job_id, outbox)


async def _send(websocket: WebSocket, message: dict[str, Any]) -> bool:
    try:
        await websocket.send_json(message)
    except Exception:
        return False
    return True


def _handle(
    message: dict[str, Any] | None,
    user: str,
    store: Store,
    hub: JobHub,
    outbox: asyncio.Queue[dict[str, Any]],
    subscribed: set[str],
) -> dict[str, Any] | None:
    """Apply one client frame. Returns a reply to send, or None."""
    if message is None:
        return _error("bad_frame", "frames must be JSON objects")
    action, topic = message.get("action"), message.get("topic")
    if action not in ("subscribe", "unsubscribe"):
        return _error("bad_frame", "action must be subscribe or unsubscribe", topic)
    if not isinstance(topic, str) or not topic.startswith("job/"):
        return _error("bad_topic", "topic must be job/<job_id>", topic)
    job_id = topic.removeprefix("job/")

    if action == "unsubscribe":
        subscribed.discard(job_id)
        hub.unsubscribe(job_id, outbox)
        return None
    try:
        job = store.job(user, job_id)
    except ApiError as exc:
        return {"error": exc.body(), "topic": topic}
    if job_id not in subscribed and len(subscribed) >= MAX_SUBSCRIPTIONS:
        return _error("limit_reached", f"at most {MAX_SUBSCRIPTIONS} subscriptions", topic)
    subscribed.add(job_id)
    hub.subscribe(job_id, outbox)
    # Registered before the snapshot, so no update can fall between the two.
    return {"topic": topic, "data": job.view()}


async def _close(websocket: WebSocket, code: int) -> None:
    with contextlib.suppress(Exception):
        await websocket.close(code=code)
