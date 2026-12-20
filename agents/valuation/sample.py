"""Write fixtures/valuation_sample.json, the valuation the web app shows in sample mode.

It is real output of ``agent.value_design`` on the two sample plans and the made-up listings in
fixtures/listings_sample.json. A test fails when the file and the code drift apart; rerun this
after changing the model, the options or the listings:

    uv run python -m agents.valuation.sample
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from agents.valuation.agent import value_design

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "fixtures"
LISTINGS = FIXTURES / "listings_sample.json"
TARGET = FIXTURES / "valuation_sample.json"
# Sample project id -> plan fixture, as in web/lib/api/client.ts (SAMPLE_PROJECTS).
SAMPLE_PROJECTS = {"sample-2bhk": "plan_2bhk.json", "sample-villa": "plan_g1_villa.json"}
LOCALITY = "Sample Nagar (fictional)"
NOTE = (
    "SAMPLE DATA: made-up listings, not real rents or prices. Output of agents/valuation on the "
    "fixture plans and fixtures/listings_sample.json. Regenerate with: "
    "uv run python -m agents.valuation.sample"
)


def build_sample() -> dict[str, Any]:
    listings = json.loads(LISTINGS.read_text(encoding="utf-8"))["listings"]
    out: dict[str, Any] = {"_note": NOTE}
    for project_id, plan_file in SAMPLE_PROJECTS.items():
        plan = json.loads((FIXTURES / plan_file).read_text(encoding="utf-8"))
        out[project_id] = value_design(plan, listings, LOCALITY)
    return out


def render(sample: dict[str, Any]) -> str:
    return json.dumps(sample, indent=2, ensure_ascii=False) + "\n"


def main() -> None:
    TARGET.write_text(render(build_sample()), encoding="utf-8")
    print(f"wrote {TARGET.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
