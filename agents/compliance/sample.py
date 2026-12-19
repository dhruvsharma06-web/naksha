"""Write fixtures/findings_sample.json: the compliance checks run on the two sample plans.

The file is real output of `checks.check`, keyed by the web app's sample project ids, so sample
mode shows what the checks find rather than invented findings. A test fails when the file and the
checks drift apart; rerun this after changing a rule:

    uv run python -m agents.compliance.sample
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from agents.compliance.checks import check

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "fixtures"
TARGET = FIXTURES / "findings_sample.json"
# Sample project id -> plan fixture, as in web/lib/api/client.ts (SAMPLE_PROJECTS).
SAMPLE_PROJECTS = {"sample-2bhk": "plan_2bhk.json", "sample-villa": "plan_g1_villa.json"}
NOTE = (
    "SAMPLE DATA, not a review of a real project: output of agents/compliance/checks.py on the "
    "fixture plans. Regenerate with: uv run python -m agents.compliance.sample"
)


def build_sample() -> dict[str, Any]:
    out: dict[str, Any] = {"_note": NOTE}
    for project_id, plan_file in SAMPLE_PROJECTS.items():
        plan = json.loads((FIXTURES / plan_file).read_text(encoding="utf-8"))
        out[project_id] = check(plan)
    return out


def render(sample: dict[str, Any]) -> str:
    return json.dumps(sample, indent=2, ensure_ascii=False) + "\n"


def main() -> None:
    TARGET.write_text(render(build_sample()), encoding="utf-8")
    print(f"wrote {TARGET.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
