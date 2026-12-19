"""Write fixtures/renovation_sample.json, the renovation the web app shows in sample mode.

It is real output of ``agent.handle`` on a made-up sketch and change list below (no model call,
no photos: photo notes need the live model). A test fails when the file and the code drift
apart; rerun after changing the sketch, the pricing or the rates:

    uv run python -m agents.renovation.sample
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from agents.renovation.agent import handle

ROOT = Path(__file__).resolve().parents[2]
TARGET = ROOT / "fixtures" / "renovation_sample.json"
PROJECT_ID = "sample-2bhk"
SKETCH = {
    "rooms": [
        {"name": "Living room", "type": "living", "width_m": 4.5, "depth_m": 3.6, "row": 0},
        {"name": "Kitchen", "type": "kitchen", "width_m": 2.7, "depth_m": 3.6, "row": 0},
        {"name": "Bedroom", "type": "bedroom", "width_m": 3.6, "depth_m": 3.3, "row": 1},
        {"name": "Toilet", "type": "toilet", "width_m": 1.5, "depth_m": 3.3, "row": 1},
        {"name": "Passage", "type": "passage", "width_m": 2.1, "depth_m": 3.3, "row": 1},
    ],
    "entrance": "Living room",
}
CHANGES = [
    {"room": "f0_kitchen", "kind": "retile_floor"},
    {"room": "f0_toilet", "kind": "retile_floor"},
    {"room": "f0_living_room", "kind": "repaint_walls"},
    {"room": "f0_bedroom", "kind": "repaint_walls"},
    {"room": "f0_bedroom", "kind": "new_partition", "length_m": 1.8},
    {"room": "f0_kitchen", "kind": "new_window"},
]
NOTE = (
    "SAMPLE DATA: a made-up flat and change list, not a real home. Output of agents/renovation "
    "on the sketch and changes in agents/renovation/sample.py. Regenerate with: "
    "uv run python -m agents.renovation.sample"
)


def build_sample() -> dict[str, Any]:
    out = handle({"sketch": SKETCH, "changes": CHANGES}, _no_model)
    if "error" in out:
        raise RuntimeError(f"sample failed: {out['error']}")
    return {"_note": NOTE, PROJECT_ID: {"sketch": SKETCH, "changes": CHANGES, **out}}


def _no_model(_tools: list[Any]) -> Any:
    raise AssertionError("the sample has no question; no model is built")


def render(sample: dict[str, Any]) -> str:
    return json.dumps(sample, indent=2, ensure_ascii=False) + "\n"


def main() -> None:
    TARGET.write_text(render(build_sample()), encoding="utf-8")
    print(f"wrote {TARGET.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
