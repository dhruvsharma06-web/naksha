"""Owner approval before any message to a contractor or vendor (CLAUDE.md rule).

Nothing in Naksha sends a message to a third party except ``ApprovalGate.send``, and it sends
only what an owner approved, exactly as approved, once:

1. ``request_owner_approval`` stores the recipient, the exact text, why it is sent and which
   agent asked, as ``pending``. Nothing is sent.
2. The owner, and only the owner, approves or rejects it (``decide``), within ``PENDING_TTL_S``.
3. ``send`` takes only the approval id: the recipient and text come from the record, so whoever
   asks to send (an agent, a model) cannot change them. It sends at most once, within
   ``APPROVED_TTL_S`` of the approval; the record says ``sent`` or ``failed`` afterwards and is
   never sent again (a failed send needs a new approval). Through the agent tools, only the
   agent that asked for an approval can send it.

The agent tools (``approval_tools``) are bound to one owner, project and agent by the runtime,
never by the model: a model can ask for an approval and send an approved message, nothing else.

Limits against spam and cost (a looping or prompt-injected model): pending requests per owner
and per project, requests per owner per day, sends per recipient per day, no second identical
pending request; terminal records are forgotten after ``KEEP_TERMINAL_S``.

The text is cleaned so the owner reads what is sent: NFKC, only letters, marks, numbers,
punctuation, symbols, spaces and line breaks; at most 2 line breaks in a row and
``MAX_LINES`` lines; at most 3 combining marks per letter; no links.

ONE PROCESS ONLY. Records and the lock live in this process. Before the gate is used by more
than one process (several API tasks, AgentCore sessions), it must move to Aurora with each
state change as one conditional statement (e.g. ``UPDATE ... SET status='sending' WHERE id=...
AND owner=... AND status='approved' AND decided_at > now() - interval '24 hours' RETURNING``,
send only if a row came back), never read-then-write; a record stuck in ``sending`` after a
crash is never retried automatically (the provider may have delivered it).

Still to build (docs/decisions.md): recipients from the project's contractor list (today any
+91 mobile; the owner's screen must show the number prominently), the owner's approve endpoint,
and the real sender.
"""

from __future__ import annotations

import re
import secrets
import threading
import time
import unicodedata
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal, Protocol

from strands import tool

Status = Literal["pending", "approved", "rejected", "expired", "sending", "sent", "failed"]
PURPOSES: frozenset[str] = frozenset({"negotiation", "deviation", "care_reminder"})
TERMINAL: frozenset[str] = frozenset({"rejected", "expired", "sent", "failed"})

PENDING_TTL_S = 48 * 3600  # facts behind a negotiation or deviation change; ask again after
APPROVED_TTL_S = 24 * 3600  # an approval is for now, not for any time later
KEEP_TERMINAL_S = 30 * 24 * 3600
DAY_S = 24 * 3600

MAX_TEXT_CHARS = 1000
MAX_LINES = 15
MAX_MARKS_PER_LETTER = 3
MAX_PENDING_PER_OWNER = 20
MAX_PENDING_PER_PROJECT = 10
MAX_REQUESTS_PER_OWNER_PER_DAY = 50
MAX_SENDS_PER_RECIPIENT_PER_DAY = 10

# Indian mobile numbers only, as at sign-up (infra/lambda/pre-signup).
INDIAN_MOBILE = re.compile(r"^\+91[6-9][0-9]{9}$")
APPROVAL_ID = re.compile(r"^apr_[0-9a-f]{32}$")
NAME = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")  # owner (Cognito sub), project id, agent name
LINK = re.compile(
    r"(?i)(https?:|www\.|wa\.me|bit\.ly|://|\b[a-z0-9-]+\.(com|in|io|me|ly|net|org)\b)"
)
ALLOWED_CATEGORIES = ("L", "M", "N", "P", "S")
LINE_BREAKS = {"\n", " ", " ", "\r", "\x0b", "\x0c", "\x85"}


class ApprovalError(Exception):
    """A request the gate refuses; ``code`` is safe to show (``not_found`` hides others' ids)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class Sender(Protocol):
    def __call__(self, recipient: str, text: str) -> str:
        """Send one WhatsApp message; return the provider's message id; raise on failure."""
        ...


@dataclass
class Approval:
    id: str
    owner: str
    project_id: str
    requested_by: str
    recipient: str
    text: str
    purpose: str
    status: Status
    created_at: float
    decided_at: float | None = None
    sent_at: float | None = None
    message_id: str | None = None

    def public(self) -> dict[str, Any]:
        """What the owner sees, all from the stored record."""
        return {
            "approval_id": self.id,
            "project_id": self.project_id,
            "recipient": self.recipient,
            "text": self.text,
            "purpose": self.purpose,
            "status": self.status,
        }


def clean_text(text: Any) -> str:
    """The text as the owner will read it and the contractor will receive it, or ApprovalError."""
    if not isinstance(text, str):
        raise ApprovalError("bad_request", "text must be a string")
    if len(text) > 4 * MAX_TEXT_CHARS:
        raise ApprovalError("bad_request", f"text is longer than {MAX_TEXT_CHARS} characters")
    out: list[str] = []
    marks = 0
    for c in unicodedata.normalize("NFKC", text):
        if c in LINE_BREAKS:
            out.append("\n")
            marks = 0
            continue
        cat = unicodedata.category(c)
        if cat == "Zs" or c == "\t":
            out.append(" ")
            marks = 0
        elif cat.startswith("M"):
            marks += 1
            if marks <= MAX_MARKS_PER_LETTER and out and out[-1] not in " \n":
                out.append(c)
        elif cat.startswith(ALLOWED_CATEGORIES):
            out.append(c)
            marks = 0
        # Anything else (controls, format and bidi characters, private use, unassigned,
        # surrogates) is dropped.
    lines = [" ".join(line.split()) for line in "".join(out).split("\n")]
    cleaned = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    if not cleaned:
        raise ApprovalError("bad_request", "text is empty")
    if len(cleaned) > MAX_TEXT_CHARS:
        raise ApprovalError("bad_request", f"text is longer than {MAX_TEXT_CHARS} characters")
    if cleaned.count("\n") + 1 > MAX_LINES:
        raise ApprovalError("bad_request", f"text has more than {MAX_LINES} lines")
    if LINK.search(cleaned):
        raise ApprovalError("bad_request", "messages to contractors may not contain links")
    return cleaned


def _name(value: Any, what: str) -> str:
    if not isinstance(value, str) or not NAME.match(value):
        raise ApprovalError("bad_request", f"{what} is not a valid id")
    return value


class ApprovalGate:
    """Approval records and the only way to send a message to a third party. One process only."""

    def __init__(self, sender: Sender, clock: Callable[[], float] = time.time) -> None:
        self._sender = sender
        self._clock = clock
        self._lock = threading.Lock()
        self._records: dict[str, Approval] = {}
        self._requests: dict[str, deque[float]] = {}  # owner -> request times (last day)
        self._sends: dict[str, deque[float]] = {}  # recipient -> send times (last day)

    # Owner-side --------------------------------------------------------------------------

    def request_owner_approval(
        self,
        owner: str,
        project_id: str,
        recipient: str,
        text: str,
        purpose: str,
        requested_by: str = "owner",
    ) -> Approval:
        """Store a message for the owner to approve. Sends nothing."""
        owner = _name(owner, "owner")
        project_id = _name(project_id, "project")
        requested_by = _name(requested_by, "requested_by")
        if not isinstance(recipient, str) or not INDIAN_MOBILE.match(recipient):
            raise ApprovalError("bad_request", "recipient must be an Indian mobile (+91...)")
        if purpose not in PURPOSES:
            raise ApprovalError("bad_request", f"purpose must be one of {sorted(PURPOSES)}")
        cleaned = clean_text(text)
        with self._lock:
            now = self._clock()
            self._expire(now)
            waiting = [
                r for r in self._records.values() if r.owner == owner and r.status == "pending"
            ]
            if len(waiting) >= MAX_PENDING_PER_OWNER:
                raise ApprovalError("limit_reached", "too many messages are waiting for approval")
            if sum(r.project_id == project_id for r in waiting) >= MAX_PENDING_PER_PROJECT:
                raise ApprovalError("limit_reached", "too many messages wait for this project")
            if any(
                r.project_id == project_id and r.recipient == recipient and r.text == cleaned
                for r in waiting
            ):
                raise ApprovalError("duplicate", "the same message is already waiting for approval")
            recent = _window(self._requests, owner, now)
            if len(recent) >= MAX_REQUESTS_PER_OWNER_PER_DAY:
                raise ApprovalError("limit_reached", "too many messages asked for today")
            recent.append(now)
            record = Approval(
                id=f"apr_{secrets.token_hex(16)}",
                owner=owner,
                project_id=project_id,
                requested_by=requested_by,
                recipient=recipient,
                text=cleaned,
                purpose=purpose,
                status="pending",
                created_at=now,
            )
            self._records[record.id] = record
            return record

    def get(self, owner: str, approval_id: str) -> Approval:
        with self._lock:
            self._expire(self._clock())
            return self._mine(owner, approval_id)

    def decide(self, owner: str, approval_id: str, approve: bool) -> Approval:
        """The owner approves or rejects a pending message. Only once, only the owner."""
        if not isinstance(approve, bool):
            raise ApprovalError("bad_request", "approve must be true or false")
        with self._lock:
            now = self._clock()
            self._expire(now)
            record = self._mine(owner, approval_id)
            if record.status != "pending":
                raise ApprovalError("conflict", f"this message is already {record.status}")
            record.status = "approved" if approve else "rejected"
            record.decided_at = now
            return record

    # Sending -----------------------------------------------------------------------------

    def send(
        self,
        owner: str,
        approval_id: str,
        project_id: str | None = None,
        requested_by: str | None = None,
    ) -> Approval:
        """Send an approved message, exactly as approved, at most once.

        With ``project_id`` / ``requested_by`` (the agent tools pass both), only an approval of
        that project that the same agent asked for.
        """
        with self._lock:
            now = self._clock()
            self._expire(now)
            record = self._mine(owner, approval_id)
            if (project_id is not None and record.project_id != project_id) or (
                requested_by is not None and record.requested_by != requested_by
            ):
                raise ApprovalError("not_found", "approval not found")
            if record.status != "approved":
                raise ApprovalError(
                    "not_approved", f"this message is {record.status}, not approved"
                )
            sends = _window(self._sends, record.recipient, now)
            if len(sends) >= MAX_SENDS_PER_RECIPIENT_PER_DAY:
                raise ApprovalError("limit_reached", "too many messages to this number today")
            sends.append(now)
            record.status = "sending"  # claimed: a second send cannot pass the check above
            recipient, text = record.recipient, record.text
        try:
            message_id = self._sender(recipient, text)
        except BaseException as exc:
            with self._lock:
                record.status = "failed"
            if not isinstance(exc, Exception):
                raise  # cancelled or interrupted: marked failed, never retried
            raise ApprovalError(
                "send_failed",
                "the message may not have been sent; check with the recipient before asking again",
            ) from None  # the provider's error may hold the number and text: not chained
        with self._lock:
            record.status = "sent"
            record.sent_at = self._clock()
            record.message_id = str(message_id)
            return record

    # Internals ---------------------------------------------------------------------------

    def _mine(self, owner: str, approval_id: str) -> Approval:
        record = self._records.get(approval_id) if isinstance(approval_id, str) else None
        if record is None or record.owner != owner:
            raise ApprovalError("not_found", "approval not found")
        return record

    def _expire(self, now: float) -> None:
        for r in list(self._records.values()):
            stale_pending = r.status == "pending" and now - r.created_at > PENDING_TTL_S
            approved_age = now - (r.decided_at or r.created_at)
            stale_approval = r.status == "approved" and approved_age > APPROVED_TTL_S
            if stale_pending or stale_approval:
                r.status = "expired"
                r.decided_at = now
            if r.status in TERMINAL and now - (r.sent_at or r.decided_at or now) > KEEP_TERMINAL_S:
                del self._records[r.id]


def _window(log: dict[str, deque[float]], key: str, now: float) -> deque[float]:
    """The times in the last day for ``key`` (older ones dropped)."""
    times = log.setdefault(key, deque())
    while times and now - times[0] >= DAY_S:
        times.popleft()
    return times


def approval_tools(gate: ApprovalGate, owner: str, project_id: str, agent: str) -> list[Any]:
    """The two agent tools, bound to one owner, project and agent by the runtime (never by
    the model)."""
    _name(owner, "owner")
    _name(project_id, "project")
    _name(agent, "agent")

    @tool
    def request_owner_approval(recipient: str, text: str, purpose: str) -> dict[str, Any]:
        """Ask the owner to approve a WhatsApp message before it is sent. Sends nothing.

        Args:
            recipient: The contractor's or vendor's Indian mobile number, as +91XXXXXXXXXX.
            text: The exact message, plain text without links. The owner sees and approves
                this text; it cannot change afterwards.
            purpose: Why it is sent: negotiation, deviation or care_reminder.
        """
        try:
            record = gate.request_owner_approval(
                owner, project_id, recipient, text, purpose, requested_by=agent
            )
        except ApprovalError as exc:
            return {"status": "error", "code": exc.code, "message": exc.message}
        return {"status": "pending", "approval_id": record.id}

    @tool
    def send_approved_message(approval_id: str) -> dict[str, Any]:
        """Send a message the owner has approved, exactly as approved. Only works once.

        Args:
            approval_id: The id request_owner_approval returned.
        """
        if not isinstance(approval_id, str) or not APPROVAL_ID.match(approval_id):
            return {"status": "error", "code": "not_found", "message": "approval not found"}
        try:
            record = gate.send(owner, approval_id, project_id, requested_by=agent)
        except ApprovalError as exc:
            return {"status": "error", "code": exc.code, "message": exc.message}
        return {"status": "sent", "approval_id": record.id}

    return [request_owner_approval, send_approved_message]
