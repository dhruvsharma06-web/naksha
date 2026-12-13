"""The owner-approval gate: nothing reaches a contractor unless the owner approved it, as is."""

from __future__ import annotations

import json
import threading
import unicodedata

import pytest
from strands import Agent

from agents.common import approvals
from agents.common.approvals import (
    APPROVED_TTL_S,
    MAX_PENDING_PER_OWNER,
    MAX_TEXT_CHARS,
    PENDING_TTL_S,
    ApprovalError,
    ApprovalGate,
    approval_tools,
)
from agents.common.testing import ScriptedModel

PHONE = "+919876543210"
TEXT = "Please move the bedroom door 12 cm towards the corner, as in the approved plan."


class FakeSender:
    def __init__(self, fail: bool = False) -> None:
        self.sent: list[tuple[str, str]] = []
        self.fail = fail

    def __call__(self, recipient: str, text: str) -> str:
        if self.fail:
            raise RuntimeError("provider down")
        self.sent.append((recipient, text))
        return f"wamid.{len(self.sent)}"


class Clock:
    def __init__(self) -> None:
        self.now = 1_000_000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def sender():
    return FakeSender()


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def gate(sender, clock):
    return ApprovalGate(sender, clock)


def pending(gate, owner="alice", project="prj_1", text=TEXT, purpose="deviation"):
    return gate.request_owner_approval(owner, project, PHONE, text, purpose)


# The rule ----------------------------------------------------------------------------------


def test_nothing_is_sent_before_the_owner_approves(gate, sender):
    record = pending(gate)
    assert record.status == "pending"
    assert sender.sent == []
    with pytest.raises(ApprovalError) as exc:
        gate.send("alice", record.id)
    assert exc.value.code == "not_approved"
    assert sender.sent == []


def test_an_approved_message_is_sent_once_exactly_as_approved(gate, sender):
    record = pending(gate)
    gate.decide("alice", record.id, True)
    sent = gate.send("alice", record.id)
    assert (sent.status, sent.message_id) == ("sent", "wamid.1")
    assert sender.sent == [(PHONE, TEXT)]
    with pytest.raises(ApprovalError) as exc:
        gate.send("alice", record.id)
    assert exc.value.code == "not_approved"
    assert len(sender.sent) == 1


def test_a_rejected_message_is_never_sent(gate, sender):
    record = pending(gate)
    gate.decide("alice", record.id, False)
    with pytest.raises(ApprovalError):
        gate.send("alice", record.id)
    assert sender.sent == []


def test_only_the_owner_can_see_decide_or_send(gate, sender):
    record = pending(gate)
    for call in (
        lambda: gate.get("bob", record.id),
        lambda: gate.decide("bob", record.id, True),
        lambda: gate.send("bob", record.id),
    ):
        with pytest.raises(ApprovalError) as exc:
            call()
        assert exc.value.code == "not_found"  # never "exists but not yours"
    assert gate.get("alice", record.id).status == "pending"


def test_a_decision_is_final(gate):
    record = pending(gate)
    gate.decide("alice", record.id, False)
    with pytest.raises(ApprovalError) as exc:
        gate.decide("alice", record.id, True)
    assert exc.value.code == "conflict"


@pytest.mark.parametrize("approve", [1, "yes", None])
def test_decide_needs_a_real_boolean(gate, approve):
    with pytest.raises(ApprovalError):
        gate.decide("alice", pending(gate).id, approve)


def test_a_failed_send_is_never_retried_on_the_same_approval(clock):
    sender = FakeSender(fail=True)
    gate = ApprovalGate(sender, clock)
    record = pending(gate)
    gate.decide("alice", record.id, True)
    with pytest.raises(ApprovalError) as exc:
        gate.send("alice", record.id)
    assert exc.value.code == "send_failed"
    assert gate.get("alice", record.id).status == "failed"
    sender.fail = False
    with pytest.raises(ApprovalError):
        gate.send("alice", record.id)
    assert sender.sent == []


def test_two_sends_at_once_send_one_message(clock):
    started, release = threading.Event(), threading.Event()
    sent: list[str] = []

    def slow(recipient: str, text: str) -> str:
        started.set()
        release.wait(5)
        sent.append(text)
        return "wamid.1"

    gate = ApprovalGate(slow, clock)
    record = pending(gate)
    gate.decide("alice", record.id, True)
    first = threading.Thread(target=gate.send, args=("alice", record.id))
    first.start()
    assert started.wait(5)
    with pytest.raises(ApprovalError) as exc:
        gate.send("alice", record.id)  # while the first is still sending
    assert exc.value.code == "not_approved"
    release.set()
    first.join(5)
    assert sent == [TEXT]


# Expiry ------------------------------------------------------------------------------------


def test_unanswered_requests_expire(gate, clock):
    record = pending(gate)
    clock.now += PENDING_TTL_S + 1
    assert gate.get("alice", record.id).status == "expired"
    with pytest.raises(ApprovalError):
        gate.decide("alice", record.id, True)


def test_an_approval_must_be_used_within_a_day(gate, clock, sender):
    record = pending(gate)
    gate.decide("alice", record.id, True)
    clock.now += APPROVED_TTL_S + 1
    with pytest.raises(ApprovalError) as exc:
        gate.send("alice", record.id)
    assert exc.value.code == "not_approved"
    assert gate.get("alice", record.id).status == "expired"
    assert sender.sent == []


# What may be asked -------------------------------------------------------------------------


@pytest.mark.parametrize(
    "recipient", ["+15555550100", "9876543210", "+91987654321", "+915876543210", "", None]
)
def test_recipient_must_be_an_indian_mobile(gate, recipient):
    with pytest.raises(ApprovalError) as exc:
        gate.request_owner_approval("alice", "prj_1", recipient, TEXT, "deviation")
    assert exc.value.code == "bad_request"


@pytest.mark.parametrize("text", ["", "   ", None, 5, "x" * (MAX_TEXT_CHARS + 1)])
def test_text_must_be_real_and_short(gate, text):
    with pytest.raises(ApprovalError):
        gate.request_owner_approval("alice", "prj_1", PHONE, text, "deviation")


def test_text_is_normalised_so_the_owner_reads_what_is_sent(gate):
    record = gate.request_owner_approval(
        "alice", "prj_1", PHONE, "  Pay ₹ 5,000​ now\x07\nThanks ", "negotiation"
    )
    assert record.text == "Pay ₹ 5,000 now Thanks"  # one paragraph
    fullwidth = gate.request_owner_approval("alice", "prj_1", PHONE, "ＡBC", "negotiation")
    assert fullwidth.text == "ABC"


@pytest.mark.parametrize(
    ("raw", "clean"),
    [
        ("line one\u2028line two\u2029three", "line one line two three"),
        ("pay \u202eevil\u202c now", "pay evil now"),  # bidi override dropped
        ("ok\U000e0001\U000e0041 tag", "ok tag"),  # tag characters dropped
        ("ok\ue000 private", "ok private"),  # private use dropped
        ("ok\u0378 unassigned", "ok unassigned"),
        ("a\n\n\n\n\nb", "a b"),  # line breaks become one space
        # NFKC makes e + U+0301 one letter; then at most 3 marks stay on it.
        ("e\u0301\u0301\u0301\u0301\u0301 zalgo", "\xe9\u0301\u0301\u0301 zalgo"),
        ("tabs\tand   spaces", "tabs and spaces"),
        ("कृपया दरवाज़ा ठीक करें।", "कृपया दरवाज़ा ठीक करें।"),  # Hindi survives
    ],
)
def test_text_cleaning(raw, clean):
    assert approvals.clean_text(raw) == unicodedata.normalize("NFKC", clean)


@pytest.mark.parametrize(
    "text",
    [
        "pay at https://evil.example now",
        "see www.example.org",
        "msg wa.me/919876543210",
        "visit pay-now.in today",
        "x" * (MAX_TEXT_CHARS + 1),
    ],
)
def test_links_and_long_messages_are_refused(text):
    with pytest.raises(ApprovalError):
        approvals.clean_text(text)


@pytest.mark.parametrize("purpose", ["", "marketing", None])
def test_purpose_must_be_known(gate, purpose):
    with pytest.raises(ApprovalError):
        gate.request_owner_approval("alice", "prj_1", PHONE, TEXT, purpose)


def test_pending_requests_are_capped_per_owner_and_project(gate):
    for n in range(approvals.MAX_PENDING_PER_PROJECT):
        pending(gate, text=f"{TEXT} ({n})")
    with pytest.raises(ApprovalError) as exc:
        pending(gate, text="one more")
    assert exc.value.code == "limit_reached"
    for n in range(MAX_PENDING_PER_OWNER - approvals.MAX_PENDING_PER_PROJECT):
        pending(gate, project="prj_2", text=f"{TEXT} [{n}]")
    with pytest.raises(ApprovalError) as exc:
        pending(gate, project="prj_3", text="again")
    assert exc.value.code == "limit_reached"
    pending(gate, owner="bob")  # another owner is not affected


def test_the_same_message_cannot_wait_twice(gate):
    pending(gate)
    with pytest.raises(ApprovalError) as exc:
        pending(gate)
    assert exc.value.code == "duplicate"
    pending(gate, project="prj_2")  # same text for another project is fine


def test_requests_per_owner_per_day_count_rejected_ones_too(gate, clock):
    for n in range(approvals.MAX_REQUESTS_PER_OWNER_PER_DAY):
        gate.decide("alice", pending(gate, text=f"{TEXT} ({n})").id, False)
    with pytest.raises(ApprovalError) as exc:
        pending(gate, text="one more")
    assert exc.value.code == "limit_reached"
    clock.now += approvals.DAY_S
    pending(gate, text="next day")


def test_sends_per_recipient_per_day_are_capped(gate, sender):
    limit = approvals.MAX_SENDS_PER_RECIPIENT_PER_DAY
    ids = []
    for n in range(limit + 1):
        record = pending(gate, project=f"prj_{n}", text=f"{TEXT} ({n})")
        gate.decide("alice", record.id, True)
        ids.append(record.id)
    for approval_id in ids[:limit]:
        gate.send("alice", approval_id)
    with pytest.raises(ApprovalError) as exc:
        gate.send("alice", ids[-1])
    assert exc.value.code == "limit_reached"
    assert gate.get("alice", ids[-1]).status == "approved"  # not used up; can go tomorrow
    assert len(sender.sent) == limit


def test_finished_records_are_forgotten_after_a_month(gate, clock):
    record = pending(gate)
    gate.decide("alice", record.id, False)
    clock.now += approvals.KEEP_TERMINAL_S + 1
    with pytest.raises(ApprovalError) as exc:
        gate.get("alice", record.id)
    assert exc.value.code == "not_found"


def test_ttl_boundaries_are_inclusive(gate, clock):
    record = pending(gate)
    clock.now += PENDING_TTL_S
    assert gate.get("alice", record.id).status == "pending"  # exactly the TTL: still valid
    gate.decide("alice", record.id, True)
    clock.now += APPROVED_TTL_S
    assert gate.get("alice", record.id).status == "approved"
    clock.now += 1
    assert gate.get("alice", record.id).status == "expired"


def test_an_interrupted_send_is_failed_and_not_hidden(clock):
    def interrupted(recipient, text):
        raise KeyboardInterrupt

    gate = ApprovalGate(interrupted, clock)
    record = pending(gate)
    gate.decide("alice", record.id, True)
    with pytest.raises(KeyboardInterrupt):
        gate.send("alice", record.id)
    assert gate.get("alice", record.id).status == "failed"


def test_a_failed_send_does_not_carry_the_providers_error(clock):
    def leaky(recipient, text):
        raise RuntimeError(f"rejected {recipient}: {text}")

    gate = ApprovalGate(leaky, clock)
    record = pending(gate)
    gate.decide("alice", record.id, True)
    with pytest.raises(ApprovalError) as exc:
        gate.send("alice", record.id)
    assert exc.value.__cause__ is None
    assert exc.value.__suppress_context__
    assert PHONE not in str(exc.value)


@pytest.mark.parametrize(
    ("owner", "project"), [("", "prj_1"), ("alice", ""), ("a/b", "prj_1"), ("alice", "x" * 129)]
)
def test_owner_and_project_must_be_ids(gate, owner, project):
    with pytest.raises(ApprovalError):
        gate.request_owner_approval(owner, project, PHONE, TEXT, "deviation")


def test_public_view_has_what_the_owner_needs(gate):
    view = pending(gate).public()
    assert set(view) == {"approval_id", "project_id", "recipient", "text", "purpose", "status"}


# Agent tools -------------------------------------------------------------------------------


def test_tools_are_bound_to_owner_and_project(gate, sender):
    ask, send = approval_tools(gate, "alice", "prj_1", "site_watch")
    out = ask(recipient=PHONE, text=TEXT, purpose="deviation")
    assert out["status"] == "pending"
    approval_id = out["approval_id"]
    assert gate.get("alice", approval_id).project_id == "prj_1"
    assert send(approval_id=approval_id)["code"] == "not_approved"
    gate.decide("alice", approval_id, True)
    assert send(approval_id=approval_id) == {"status": "sent", "approval_id": approval_id}
    assert sender.sent == [(PHONE, TEXT)]


def test_tools_cannot_reach_another_owners_or_projects_approvals(gate, sender):
    bobs = gate.request_owner_approval("bob", "prj_9", PHONE, TEXT, "deviation")
    gate.decide("bob", bobs.id, True)
    other_project = gate.request_owner_approval("alice", "prj_2", PHONE, TEXT, "deviation")
    gate.decide("alice", other_project.id, True)
    _, send = approval_tools(gate, "alice", "prj_1", "site_watch")
    for approval_id in (bobs.id, other_project.id, "apr_nope", "../x", ""):
        assert send(approval_id=approval_id)["code"] == "not_found"
    assert sender.sent == []


def test_tool_errors_are_reported_not_raised(gate):
    ask, _ = approval_tools(gate, "alice", "prj_1", "site_watch")
    out = ask(recipient="+15555550100", text=TEXT, purpose="deviation")
    assert out["status"] == "error"
    assert out["code"] == "bad_request"


def test_a_model_cannot_send_without_the_owner(gate, sender, monkeypatch):
    """Through the real agent loop: the model asks, then sends at once; nothing goes out."""
    monkeypatch.setattr(approvals.secrets, "token_hex", lambda n: "a" * (2 * n))
    approval_id = "apr_" + "a" * 32
    ask, send = approval_tools(gate, "alice", "prj_1", "site_watch")
    model = ScriptedModel(
        [
            {
                "tool": "request_owner_approval",
                "input": {"recipient": PHONE, "text": TEXT, "purpose": "deviation"},
            },
            {"tool": "send_approved_message", "input": {"approval_id": approval_id}},
            {"text": "Asked the owner."},
        ]
    )
    Agent(model=model, tools=[ask, send], callback_handler=None)("Tell the contractor.")
    assert model.turns == []
    assert sender.sent == []
    assert gate.get("alice", approval_id).status == "pending"
    assert sorted(model.requests[0]["tools"]) == ["request_owner_approval", "send_approved_message"]
    # The send's result told the model why: it is not approved.
    last = json.dumps(model.requests[-1]["messages"][-1])
    assert "not_approved" in last


def test_tools_send_only_what_the_same_agent_asked_for(gate, sender):
    ask, _ = approval_tools(gate, "alice", "prj_1", "cost")
    _, send = approval_tools(gate, "alice", "prj_1", "site_watch")
    approval_id = ask(recipient=PHONE, text=TEXT, purpose="negotiation")["approval_id"]
    gate.decide("alice", approval_id, True)
    assert send(approval_id=approval_id)["code"] == "not_found"
    assert sender.sent == []


def test_a_model_cannot_pass_owner_or_project_to_the_tools(gate, monkeypatch):
    monkeypatch.setattr(approvals.secrets, "token_hex", lambda n: "b" * (2 * n))
    ask, send = approval_tools(gate, "alice", "prj_1", "site_watch")
    model = ScriptedModel(
        [
            {
                "tool": "request_owner_approval",
                "input": {
                    "recipient": PHONE,
                    "text": TEXT,
                    "purpose": "deviation",
                    "owner": "mallory",
                    "project_id": "prj_evil",
                },
            },
            {"text": "done"},
        ]
    )
    Agent(model=model, tools=[ask, send], callback_handler=None)("go")
    # Strands drops arguments a tool does not declare; the record is the bound owner's.
    (record,) = gate._records.values()
    assert (record.owner, record.project_id, record.requested_by) == (
        "alice",
        "prj_1",
        "site_watch",
    )


@pytest.mark.parametrize("agent", ["", "a b", None])
def test_tools_need_a_bound_agent_name(gate, agent):
    with pytest.raises(ApprovalError):
        approval_tools(gate, "alice", "prj_1", agent)
