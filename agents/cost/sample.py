"""Write the cost samples the web app reads in sample mode.

- fixtures/boq_sample.json: the BOQ takeoff run on the two sample plans, keyed by the web app's
  sample project ids.
- fixtures/quote_check_sample.json: fixtures/quote_sample.json checked against its project's BOQ
  and the rate benchmarks, with the counter-offer draft.

Both are real output of the code. A test fails when a file and the code drift apart; rerun this
after changing the takeoff, the quote check or the rates:

    uv run python -m agents.cost.sample
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from agents.cost.boq import takeoff
from agents.cost.negotiation import draft_counter_offer
from agents.cost.quotes import check_quote

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "fixtures"
TARGET = FIXTURES / "boq_sample.json"
QUOTE = FIXTURES / "quote_sample.json"
QUOTE_TARGET = FIXTURES / "quote_check_sample.json"
# Sample project id -> plan fixture, as in web/lib/api/client.ts (SAMPLE_PROJECTS).
SAMPLE_PROJECTS = {"sample-2bhk": "plan_2bhk.json", "sample-villa": "plan_g1_villa.json"}
NOTE = (
    "SAMPLE DATA, not a quantity survey of a real project: output of agents/cost/boq.py on the "
    "fixture plans. Regenerate with: uv run python -m agents.cost.sample"
)


def build_sample() -> dict[str, Any]:
    out: dict[str, Any] = {"_note": NOTE}
    for project_id, plan_file in SAMPLE_PROJECTS.items():
        plan = json.loads((FIXTURES / plan_file).read_text(encoding="utf-8"))
        out[project_id] = takeoff(plan)
    return out


QUOTE_NOTE = (
    "SAMPLE DATA: agents/cost/quotes.py run on fixtures/quote_sample.json, a made-up quote. The "
    "benchmarks are real MCGM 2018 schedule rates; the quote is not. Regenerate with: "
    "uv run python -m agents.cost.sample"
)


def build_quote_sample() -> dict[str, Any]:
    quote = json.loads(QUOTE.read_text(encoding="utf-8"))
    plan_file = SAMPLE_PROJECTS[quote["project_id"]]
    plan = json.loads((FIXTURES / plan_file).read_text(encoding="utf-8"))
    check = check_quote(quote, takeoff(plan))
    return {
        "_note": QUOTE_NOTE,
        quote["project_id"]: {"check": check, "negotiation": draft_counter_offer(check)},
    }


def render(sample: dict[str, Any]) -> str:
    return json.dumps(sample, indent=2, ensure_ascii=False) + "\n"


def main() -> None:
    TARGET.write_text(render(build_sample()), encoding="utf-8")
    QUOTE_TARGET.write_text(render(build_quote_sample()), encoding="utf-8")
    for path in (TARGET, QUOTE_TARGET):
        print(f"wrote {path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
