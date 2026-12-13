"""Architect: turns a brief into a validated plan_json.

With ``ARCHITECT_MODEL_ID`` set, a model lays the home out (agents/architect/generate.py)
and the plan is labelled ``data_source="model"``. Without it (local development and tests),
``design`` picks a fixture plan (agents/common/fixture_plans.py), validates it like every
other write, and labels it ``data_source="fixture"``, so sample plans are never passed off
as designed ones.
"""

from __future__ import annotations

import logging
import os
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from agents.architect.decompile import NotEditable, plan_to_layout
from agents.architect.generate import MAX_EDIT_CHARS, GenerationError, edit_layout, generate_plan
from agents.architect.layout import MAX_FLOORS, MAX_ROOMS_PER_FLOOR
from agents.common.fixture_plans import fixture_key_for_brief, load_fixture_plan
from agents.common.plan_validator import validate_plan

log = logging.getLogger("naksha.architect")

DEFAULT_REGION = "ap-south-1"
MAX_OUTPUT_TOKENS = 8192
MAX_LOGGED_PROBLEM_CHARS = 240


class DesignError(Exception):
    """The architect could not produce a valid plan. The message is our own wording."""

    def __init__(
        self, message: str, usage: dict[str, int] | None = None, code: str = "design_failed"
    ) -> None:
        super().__init__(message)
        self.usage = usage or {}
        self.code = code


@dataclass(frozen=True)
class Design:
    plan_json: dict[str, Any]
    data_source: str
    source_name: str
    warnings: tuple[str, ...] = ()
    attempts: int = 1
    usage: dict[str, int] = field(default_factory=dict)


def architect_model() -> Any:
    """The Bedrock model named by ARCHITECT_MODEL_ID, or None to use fixture plans."""
    model_id = os.environ.get("ARCHITECT_MODEL_ID", "").strip()
    if not model_id:
        return None
    from strands.models import BedrockModel  # imported late: only the real path needs boto3

    return BedrockModel(
        model_id=model_id,
        region_name=os.environ.get("AWS_REGION", DEFAULT_REGION),
        max_tokens=MAX_OUTPUT_TOKENS,
        temperature=0.2,
    )


# Tests replace this to run the real path with a scripted model.
model_provider = architect_model


def design(brief: str) -> Design:
    """A validated plan for ``brief``. Raises DesignError if no valid plan was produced."""
    try:
        model = model_provider()
    except Exception as exc:  # bad region, credentials or model settings
        log.error("architect model could not be set up: %s", type(exc).__name__)
        raise DesignError("the architect model is not available") from exc
    if model is None:
        return _fixture_design(brief)
    try:
        generated = generate_plan(brief, model)
    except GenerationError as exc:
        log.warning(
            "model plan rejected: %s; %s",
            exc,
            "; ".join(repr(p[:MAX_LOGGED_PROBLEM_CHARS]) for p in exc.problems[:5]),
        )
        raise DesignError(str(exc), exc.usage) from exc
    except Exception as exc:  # never let a surprise turn into a repeated paid design
        log.error("architect failed: %s", type(exc).__name__)  # no traceback: may hold brief text
        raise DesignError(f"the architect failed ({type(exc).__name__})") from exc
    return Design(
        plan_json=generated.plan,
        data_source="model",
        source_name=generated.model_id,
        warnings=generated.warnings,
        attempts=generated.attempts,
        usage=generated.usage,
    )


def edit(plan: dict[str, Any], request: str) -> Design:
    """``plan`` changed as the owner's ``request`` asks (F1.5), validated. Raises DesignError.

    Edits always need the model: there is no sample edit, so without ARCHITECT_MODEL_ID this
    raises ``edit_unavailable`` rather than returning an unchanged plan as if it were edited.
    """
    if not isinstance(request, str) or not request.strip() or len(request) > MAX_EDIT_CHARS:
        raise DesignError(
            f"the edit request must be 1..{MAX_EDIT_CHARS} characters", code="bad_request"
        )
    if not validate_plan(plan).ok:
        raise DesignError("the design to edit is not a valid plan", code="bad_base")
    try:
        layout = plan_to_layout(plan)
    except NotEditable as exc:
        raise DesignError(f"this design cannot be edited: {exc}", code="not_editable") from exc
    floors = layout["floors"]
    if len(floors) > MAX_FLOORS or any(
        f["level"] >= MAX_FLOORS or len(f["rooms"]) > MAX_ROOMS_PER_FLOOR for f in floors
    ):
        # The model could never write it back, so two paid calls would be wasted.
        raise DesignError(
            f"this design cannot be edited: layouts hold at most {MAX_FLOORS} floors "
            f"and {MAX_ROOMS_PER_FLOOR} rooms per floor",
            code="not_editable",
        )
    try:
        model = model_provider()
    except Exception as exc:
        log.error("architect model could not be set up: %s", type(exc).__name__)
        raise DesignError("the architect model is not available") from exc
    if model is None:
        raise DesignError("design edits need the architect model", code="edit_unavailable")
    try:
        generated = edit_layout(layout, request, model)
    except GenerationError as exc:
        log.warning(
            "model edit rejected: %s; %s",
            exc,
            "; ".join(repr(p[:MAX_LOGGED_PROBLEM_CHARS]) for p in exc.problems[:5]),
        )
        raise DesignError(str(exc), exc.usage) from exc
    except ValueError as exc:
        raise DesignError(str(exc), code="bad_request") from exc
    except Exception as exc:
        log.error("architect edit failed: %s", type(exc).__name__)
        raise DesignError(f"the architect failed ({type(exc).__name__})") from exc
    return Design(
        plan_json=generated.plan,
        data_source="model",
        source_name=generated.model_id,
        warnings=generated.warnings,
        attempts=generated.attempts,
        usage=generated.usage,
    )


def _fixture_design(brief: str) -> Design:
    key = fixture_key_for_brief(brief)
    plan = load_fixture_plan(key)
    result = validate_plan(plan)
    if not result.ok:
        raise DesignError(f"plan failed validation: {', '.join(sorted(result.codes()))}")
    return Design(
        plan_json=plan,
        data_source="fixture",
        source_name=key,
        warnings=tuple(sorted({w.code for w in result.warnings})),
    )


def summarize(plan: dict[str, Any]) -> dict[str, Any]:
    """A short description of a plan for a model to talk about (not the whole plan)."""
    floors = []
    for floor in sorted(plan["floors"], key=lambda f: f["level"]):
        rooms = Counter(r["type"] for r in floor["rooms"])
        floors.append({"level": floor["level"], "rooms": dict(sorted(rooms.items()))})
    return {"units": plan["units"], "floor_count": len(floors), "floors": floors}
