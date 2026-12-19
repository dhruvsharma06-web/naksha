"""Counter-offer drafts: only for flagged lines, always awaiting the owner's approval."""

from __future__ import annotations

import inspect
import json

import pytest

from agents.cost import negotiation
from agents.cost.boq import takeoff
from agents.cost.quotes import check_quote
from agents.cost.sample import FIXTURES

BOQ = takeoff(json.loads((FIXTURES / "plan_2bhk.json").read_text(encoding="utf-8")))
SAMPLE = json.loads((FIXTURES / "quote_sample.json").read_text(encoding="utf-8"))


def test_draft_covers_only_flagged_lines_and_waits_for_approval():
    draft = negotiation.draft_counter_offer(check_quote(SAMPLE, BOQ))
    assert draft is not None
    assert draft["status"] == "awaiting_approval" and draft["requires_owner_approval"] is True
    assert [i["line_no"] for i in draft["lines"]] == [2, 5, 11]
    # Line 2: 15.6 m3 at 14,800 against a median of 11,790.
    slab = draft["lines"][0]
    assert slab["proposed_rate_inr"] == 11790
    assert slab["saving_inr"] == pytest.approx((14800 - 11790) * 15.6)
    assert draft["saving_inr"] == pytest.approx(sum(i["saving_inr"] for i in draft["lines"]))


def test_message_cites_the_schedule_item_and_names_the_band():
    message = negotiation.draft_counter_offer(check_quote(SAMPLE, BOQ))["draft_message"]
    assert "Sample Builders (fictional)" in message
    assert "R2-CS-CW-7-c" in message and "R2-CS-MW-11-b" in message and "R2-CS-PN-5" in message
    assert "schedule rate plus 15%" in message
    assert "Rs 14,800" in message


def test_no_draft_when_nothing_is_above_range():
    check = check_quote(
        {"lines": [{"description": "RCC slab", "unit": "cum", "quantity": 15, "rate_inr": 11790}]},
        BOQ,
    )
    assert negotiation.draft_counter_offer(check) is None


@pytest.mark.parametrize(
    ("value", "text"),
    [
        (0, "Rs 0"),
        (999, "Rs 999"),
        (1000, "Rs 1,000"),
        (123456, "Rs 1,23,456"),
        (12345678.4, "Rs 1,23,45,678"),
    ],
)
def test_rupees_use_indian_grouping(value, text):
    assert negotiation._inr(value) == text


def test_module_has_no_way_to_send():
    names = {name for name, _ in inspect.getmembers(negotiation, inspect.isfunction)}
    assert not any(
        word in name for name in names for word in ("send", "notify", "whatsapp", "post")
    )
