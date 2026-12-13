"""WhatsApp sender for the approval gate (AWS End User Messaging Social).

Given only to ``ApprovalGate`` (agents/common/approvals.py): nothing else may hold a sender.

WhatsApp lets a business send free text only within 24 hours of the person's last message to
it; otherwise only a template Meta has approved can go out. Contractors will rarely have
written first, so every message goes as one approved template with the owner's approved text
as its single body parameter (``{{1}}``). The template itself is created and approved in the
WhatsApp Business account (docs/decisions.md has the proposed wording); its name and language
come from the environment, never from code or a model.

API (docs.aws.amazon.com/social-messaging/latest/APIReference/API_SendWhatsAppMessage.html):
``send_whatsapp_message(originationPhoneNumberId, message=<WhatsApp message JSON bytes>,
metaApiVersion="v<N>")`` -> ``{"messageId": ...}``.
"""

from __future__ import annotations

import json
import os
import re
from typing import Any

from agents.common.approvals import INDIAN_MOBILE, LINK, MAX_TEXT_CHARS

DEFAULT_REGION = "ap-south-1"
DEFAULT_META_API_VERSION = "v20.0"
# The sending number: its id, or its ARN in the standard partition (whose region must be the
# client's, so a mistyped or planted value cannot point sends at another region's number).
ORIGINATION_ID = re.compile(
    r"^(phone-number-id-[0-9a-zA-Z]+"
    r"|arn:aws:social-messaging:(?P<region>[a-z]{2}(-[a-z]+)+-[0-9]):[0-9]{12}"
    r":phone-number-id/[0-9a-zA-Z]+)$"
)
TEMPLATE_NAME = re.compile(r"^[a-z0-9_]{1,512}$")  # Meta: lowercase letters, digits, underscores
LANGUAGE = re.compile(r"^[a-z]{2,3}(_[A-Z]{2})?$")  # e.g. en, en_US, hi
META_VERSION = re.compile(r"^v[0-9]{1,3}\.[0-9]{1,2}$")
# Kept conservative for template parameters: one paragraph, no tabs, no long runs of spaces.
UNSENDABLE = re.compile(r"[\n\r\t]| {5,}")


class WhatsAppConfigError(ValueError):
    """The sender's configuration is missing or malformed."""


class WhatsAppSender:
    """Sends one approved text as the body parameter of the configured template."""

    def __init__(
        self,
        client: Any,
        origination_id: str,
        template_name: str,
        language: str = "en",
        meta_api_version: str = DEFAULT_META_API_VERSION,
    ) -> None:
        origin = ORIGINATION_ID.match(origination_id or "")
        if not origin:
            raise WhatsAppConfigError("WHATSAPP_ORIGINATION_ID is not a phone-number-id")
        client_region = getattr(getattr(client, "meta", None), "region_name", None)
        if origin["region"] and client_region and origin["region"] != client_region:
            raise WhatsAppConfigError("WHATSAPP_ORIGINATION_ID is in another region")
        if not TEMPLATE_NAME.match(template_name or ""):
            raise WhatsAppConfigError("WHATSAPP_TEMPLATE_NAME is not a template name")
        if not LANGUAGE.match(language or ""):
            raise WhatsAppConfigError("WHATSAPP_TEMPLATE_LANGUAGE is not a language code")
        if not META_VERSION.match(meta_api_version or ""):
            raise WhatsAppConfigError("WHATSAPP_META_API_VERSION must look like v20.0")
        self._client = client
        self._origination_id = origination_id
        self._template = template_name
        self._language = language
        self._version = meta_api_version

    def message(self, recipient: str, text: str) -> dict[str, Any]:
        """The WhatsApp message object for one approved text (checked again here)."""
        if not isinstance(recipient, str) or not INDIAN_MOBILE.match(recipient):
            raise ValueError("recipient must be an Indian mobile (+91...)")
        if not isinstance(text, str) or not text.strip() or len(text) > MAX_TEXT_CHARS:
            raise ValueError("text must be 1..MAX_TEXT_CHARS characters")
        if UNSENDABLE.search(text) or text != text.strip():
            raise ValueError("text must be one trimmed paragraph without tabs or long space runs")
        if LINK.search(text):
            raise ValueError("text must not contain links")
        return {
            "messaging_product": "whatsapp",
            "to": recipient,
            "type": "template",
            "template": {
                "name": self._template,
                "language": {"code": self._language},
                "components": [{"type": "body", "parameters": [{"type": "text", "text": text}]}],
            },
        }

    def __call__(self, recipient: str, text: str) -> str:
        body = json.dumps(self.message(recipient, text), ensure_ascii=False).encode("utf-8")
        response = self._client.send_whatsapp_message(
            originationPhoneNumberId=self._origination_id,
            message=body,
            metaApiVersion=self._version,
        )
        message_id = response.get("messageId") if isinstance(response, dict) else None
        if not isinstance(message_id, str) or not message_id:
            raise RuntimeError("the messaging service returned no message id")
        return message_id


def sender_from_env() -> WhatsAppSender | None:
    """The configured sender, or None when WhatsApp is not set up (nothing can be sent)."""
    origination = os.environ.get("WHATSAPP_ORIGINATION_ID", "").strip()
    if not origination:
        return None
    import boto3  # late: only the real path needs it
    from botocore.config import Config

    client = boto3.client(
        "socialmessaging",
        region_name=os.environ.get("AWS_REGION", DEFAULT_REGION),
        # One attempt: a retried send after a timeout could deliver the message twice.
        config=Config(
            connect_timeout=5,
            read_timeout=20,
            retries={"total_max_attempts": 1, "mode": "standard"},
        ),
    )
    return WhatsAppSender(
        client,
        origination,
        os.environ.get("WHATSAPP_TEMPLATE_NAME", "").strip(),
        os.environ.get("WHATSAPP_TEMPLATE_LANGUAGE", "en").strip(),
        os.environ.get("WHATSAPP_META_API_VERSION", DEFAULT_META_API_VERSION).strip(),
    )
