"""WhatsApp sender: one approved text as a template parameter, through the approval gate only."""

from __future__ import annotations

import json
import pathlib

import boto3
import pytest
from botocore.stub import Stubber

from agents.common import whatsapp
from agents.common.approvals import MAX_TEXT_CHARS, ApprovalError, ApprovalGate
from agents.common.whatsapp import WhatsAppConfigError, WhatsAppSender, sender_from_env

ORIGIN = "phone-number-id-0123456789abcdef0123456789abcdef"
PHONE = "+919876543210"
TEXT = "Please widen the bedroom door to 90 cm as in the approved plan."


def client():
    c = boto3.client(
        "socialmessaging",
        region_name="ap-south-1",
        aws_access_key_id="AKIAEXAMPLEEXAMPLE00",
        aws_secret_access_key="example-secret-not-real",  # noqa: S106 - fake, offline stub
    )
    return c, Stubber(c)


def sender(c, **kw):
    return WhatsAppSender(c, ORIGIN, "naksha_owner_message", **kw)


def expected_body(text=TEXT, name="naksha_owner_message", lang="en"):
    return {
        "messaging_product": "whatsapp",
        "to": PHONE,
        "type": "template",
        "template": {
            "name": name,
            "language": {"code": lang},
            "components": [{"type": "body", "parameters": [{"type": "text", "text": text}]}],
        },
    }


def test_sends_the_approved_text_as_the_templates_one_parameter():
    c, stub = client()
    body = json.dumps(expected_body(), ensure_ascii=False).encode("utf-8")
    stub.add_response(
        "send_whatsapp_message",
        {"messageId": "msg-1"},
        {"originationPhoneNumberId": ORIGIN, "message": body, "metaApiVersion": "v20.0"},
    )
    with stub:
        assert sender(c)(PHONE, TEXT) == "msg-1"
    stub.assert_no_pending_responses()


def test_hindi_text_goes_as_utf8():
    c, stub = client()
    hindi = "कृपया दरवाज़ा ठीक करें।"
    body = json.dumps(expected_body(hindi, lang="hi"), ensure_ascii=False).encode("utf-8")
    stub.add_response(
        "send_whatsapp_message",
        {"messageId": "msg-2"},
        {"originationPhoneNumberId": ORIGIN, "message": body, "metaApiVersion": "v20.0"},
    )
    with stub:
        assert sender(c, language="hi")(PHONE, hindi) == "msg-2"


@pytest.mark.parametrize(
    ("recipient", "text"),
    [
        ("+15555550100", TEXT),
        (PHONE, ""),
        (PHONE, "two\nlines"),
        (PHONE, "tab\there"),
        (PHONE, "gap     here"),
        (PHONE, f" {TEXT}"),
        (PHONE, f"{TEXT} "),
        (PHONE, "See naksha.example.com now"),
        (PHONE, "x" * (MAX_TEXT_CHARS + 1)),
    ],
)
def test_undeliverable_messages_are_refused_before_any_call(recipient, text):
    c, stub = client()
    with stub, pytest.raises(ValueError):  # no response queued: a call would fail the stub
        sender(c)(recipient, text)


def test_a_service_error_is_raised_for_the_gate_to_mark_failed():
    c, stub = client()
    stub.add_client_error(
        "send_whatsapp_message", "ThrottledRequestException", http_status_code=429
    )
    gate = ApprovalGate(sender(c))
    record = gate.request_owner_approval("alice", "prj_1", PHONE, TEXT, "deviation")
    gate.decide("alice", record.id, True)
    with stub, pytest.raises(ApprovalError) as exc:
        gate.send("alice", record.id)
    assert exc.value.code == "send_failed"
    assert gate.get("alice", record.id).status == "failed"


def test_a_reply_without_a_message_id_is_a_failure():
    c, stub = client()
    stub.add_response("send_whatsapp_message", {"messageId": ""})
    with stub, pytest.raises(RuntimeError):
        sender(c)(PHONE, TEXT)


def test_through_the_gate_end_to_end():
    c, stub = client()
    stub.add_response("send_whatsapp_message", {"messageId": "msg-9"})
    gate = ApprovalGate(sender(c))
    record = gate.request_owner_approval("alice", "prj_1", PHONE, f"  {TEXT}\n", "deviation")
    gate.decide("alice", record.id, True)
    with stub:
        sent = gate.send("alice", record.id)
    assert (sent.status, sent.message_id) == ("sent", "msg-9")


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"origination_id": "123"}, "WHATSAPP_ORIGINATION_ID"),
        ({"template_name": "Bad Name"}, "WHATSAPP_TEMPLATE_NAME"),
        ({"template_name": ""}, "WHATSAPP_TEMPLATE_NAME"),
        ({"language": "english"}, "LANGUAGE"),
        ({"meta_api_version": "20"}, "META_API_VERSION"),
    ],
)
def test_bad_configuration_is_refused(kwargs, message):
    args = {
        "origination_id": ORIGIN,
        "template_name": "naksha_owner_message",
        "language": "en",
        "meta_api_version": "v20.0",
        **kwargs,
    }
    with pytest.raises(WhatsAppConfigError, match=message):
        WhatsAppSender(object(), **args)


def test_arn_origination_ids_are_accepted_in_the_clients_region():
    arn = "arn:aws:social-messaging:ap-south-1:111111111111:phone-number-id/abc123"
    c, _ = client()
    WhatsAppSender(c, arn, "naksha_owner_message")


@pytest.mark.parametrize(
    "arn",
    [
        "arn:aws:social-messaging:us-east-1:111111111111:phone-number-id/abc123",  # other region
        "arn:aws-cn:social-messaging:cn-north-1:111111111111:phone-number-id/abc123",
        "arn:aws:sns:ap-south-1:111111111111:phone-number-id/abc123",
        "arn:aws:social-messaging:ap-south-1:1111:phone-number-id/abc123",
    ],
)
def test_foreign_or_malformed_arns_are_refused(arn):
    c, _ = client()
    with pytest.raises(WhatsAppConfigError, match="WHATSAPP_ORIGINATION_ID"):
        WhatsAppSender(c, arn, "naksha_owner_message")


def test_not_configured_means_no_sender(monkeypatch):
    monkeypatch.delenv("WHATSAPP_ORIGINATION_ID", raising=False)
    assert sender_from_env() is None


def test_configured_sender_from_env(monkeypatch):
    monkeypatch.setenv("WHATSAPP_ORIGINATION_ID", ORIGIN)
    monkeypatch.setenv("WHATSAPP_TEMPLATE_NAME", "naksha_owner_message")
    monkeypatch.setenv("AWS_REGION", "ap-south-1")
    s = sender_from_env()
    assert isinstance(s, WhatsAppSender)
    assert s._client.meta.config.retries["total_max_attempts"] == 1  # never resent blindly
    assert s._client.meta.config.connect_timeout == 5


def test_only_the_gate_module_and_this_module_use_the_messaging_client():
    """The sender is the only code that talks to WhatsApp; nothing else may call it."""
    root = pathlib.Path(__file__).resolve().parents[3]
    users = []
    for path in root.glob("**/*.py"):
        if ".venv" in path.parts or "tests" in path.parts or "node_modules" in path.parts:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        if "socialmessaging" in text or "send_whatsapp_message" in text or "WhatsAppSender" in text:
            users.append(path.relative_to(root).as_posix())
    assert users == ["agents/common/whatsapp.py"]
    assert whatsapp.__name__ == "agents.common.whatsapp"
