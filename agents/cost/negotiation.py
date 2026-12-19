"""Counter-offer draft for the overpriced lines of a checked quote.

This module only drafts. Nothing here sends a message: a draft has status ``awaiting_approval``
and goes to the owner, who edits and approves it. Sending happens elsewhere, only after
``request_owner_approval`` records the owner's approval (CLAUDE.md rule; PRD F2.5).

The draft proposes the benchmark median for each line flagged ``above_range`` and cites the
schedule item it comes from, so the contractor can check the reason.
"""

from __future__ import annotations

from typing import Any

from agents.cost.rates import RANGE_BAND

MAX_DRAFT_LINES = 20


def _inr(value: float) -> str:
    """Rupees with Indian digit grouping: 1234567.5 -> Rs 12,34,568."""
    whole = round(value)
    sign = "-" if whole < 0 else ""
    digits = str(abs(whole))
    if len(digits) > 3:
        head, tail = digits[:-3], digits[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        digits = ",".join(groups) + "," + tail
    return f"Rs {sign}{digits}"


def draft_counter_offer(check: dict[str, Any], vendor: str | None = None) -> dict[str, Any] | None:
    """A draft message for the flagged lines of ``quotes.check_quote`` output, or None if none."""
    flagged = [line for line in check.get("lines", []) if line.get("status") == "above_range"]
    if not flagged:
        return None
    flagged = flagged[:MAX_DRAFT_LINES]
    name = vendor or check.get("vendor") or "Sir/Madam"

    items = []
    body = []
    for line in flagged:
        bench = line["benchmark"]
        proposed = bench["median_in_quote_unit"]
        saving = (line["rate_inr"] - proposed) * line["quantity"]
        items.append(
            {
                "line_no": line["line_no"],
                "description": line["description"],
                "unit": line["unit"],
                "quantity": line["quantity"],
                "quoted_rate_inr": line["rate_inr"],
                "proposed_rate_inr": proposed,
                "saving_inr": round(saving, 2),
                "source": bench["source"],
            }
        )
        body.append(
            f"- Item {line['line_no']}, {line['description']}: quoted {_inr(line['rate_inr'])} per "
            f"{line['unit']}, which is {line['gap_pct']}% above the top of our benchmark range "
            f"(schedule rate plus {RANGE_BAND:.0%}). "
            f"We propose {_inr(proposed)} per {line['unit']} ({bench['source']})."
        )
    total = sum(i["saving_inr"] for i in items)
    message = "\n".join(
        [
            f"Dear {name},",
            "",
            "Thank you for the quotation. We checked each rate against a published schedule of "
            "rates. These lines are above our benchmark range:",
            "",
            *body,
            "",
            f"At these rates the quotation comes down by {_inr(total)}. Please send a revised "
            "quotation, or tell us what makes your rate higher (material grade, access, labour).",
            "",
            "Regards",
        ]
    )
    return {
        "quote_id": check.get("quote_id"),
        "status": "awaiting_approval",
        "requires_owner_approval": True,
        "lines": items,
        "saving_inr": round(total, 2),
        "draft_message": message,
    }
