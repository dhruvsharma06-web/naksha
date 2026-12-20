"""Valuation agent: rent and resale ranges for a design, from comparable listings (PRD F8).

Numbers come only from code (``model`` and ``options``). With a question, the model reads them
through the ``get_valuation`` tool and explains them; the reply always carries the code's numbers.

Run locally (needs AWS credentials with Bedrock access and a model id):

    VALUATION_MODEL_ID=<bedrock model id> AWS_REGION=ap-south-1 \
        uv run python -m agents.valuation.agent

Payload ``{"plan": plan_json, "listings": [...], "locality"?: str, "question"?: str}``.
Listings are entered by the owner (see ``listings``); no dataset is bundled.
- No question: ``{"design", "rent", "sale", "options", "rejected_listings", "notes"}``; no model
  call. ``rent`` and ``sale`` are ``{available: true, middle_inr, low_inr, high_inr, method,
  interval, r2, basis, notes}`` or ``{available: false, reason}``.
- With a question: the same, plus ``{"answer", "usage", "model_id"}``, or ``answer_error`` when
  the model cannot be built (``model_not_configured``) or fails (``model_unavailable``).
- Bad input: ``{"error": {"code", "message", "retryable"}}``, code ``bad_request`` or
  ``plan_invalid``.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable
from dataclasses import asdict
from typing import Any

from bedrock_agentcore.runtime import BedrockAgentCoreApp
from strands import Agent, tool
from strands.models import BedrockModel

from agents.cost.boq import InvalidPlan
from agents.valuation.features import features_of, floor_geoms
from agents.valuation.listings import MAX_TEXT_CHARS, BadListings, parse_listings
from agents.valuation.model import MIN_COMPARABLES, MIN_REGRESSION, estimate
from agents.valuation.options import design_options

SYSTEM_PROMPT = (
    "You are Naksha's rent and resale assistant for homes in India. Take every number from the "
    "get_valuation tool; never estimate, adjust or invent rents, prices or ranges. Always give a "
    "range, not a single number, and say what it rests on: how many listings, from which "
    "source and locality. If an estimate is unavailable, give the reason. These are estimates "
    "from listings the owner entered, not a valuation report. Answer in a few short sentences."
)
MAX_QUESTION_CHARS = 2000
DEFAULT_REGION = "ap-south-1"
NOTES = (
    "Estimates come only from the listings entered with this request; Naksha has no licensed "
    "rent or price dataset.",
    f"With {MIN_REGRESSION} or more listings of a kind: a regression on log price with an 80% "
    f"prediction range. With {MIN_COMPARABLES} to {MIN_REGRESSION - 1}: price per m2 only.",
    "Carpet area is measured from the drawing (clear room areas, no balconies or terraces).",
    "Rent is per month. Neither figure is a formal valuation.",
)
logger = logging.getLogger(__name__)

app = BedrockAgentCoreApp()


def make_valuation_tool(result: dict[str, Any]) -> Any:
    """The agent's only tool: the valuation already computed for this request."""

    @tool
    def get_valuation() -> dict[str, Any]:
        """Rent (per month) and sale price ranges for the user's design, with the listings they
        rest on, and the value change from design options (extra bedroom, rentable ground floor).
        Amounts are rupees.
        """
        return result

    return get_valuation


def build_agent(tools: list[Any]) -> Agent:
    """Build the real agent. The model id comes from the environment, never from code."""
    model_id = os.environ.get("VALUATION_MODEL_ID", "").strip()
    if not model_id:
        raise RuntimeError("VALUATION_MODEL_ID is not set")
    region = os.environ.get("AWS_REGION", DEFAULT_REGION)
    model = BedrockModel(model_id=model_id, region_name=region)
    return Agent(model=model, system_prompt=SYSTEM_PROMPT, tools=tools, callback_handler=None)


def _error(code: str, message: str, retryable: bool = False) -> dict[str, Any]:
    return {"error": {"code": code, "message": message, "retryable": retryable}}


def _model_id(agent: Any) -> str:
    config = getattr(getattr(agent, "model", None), "config", None)
    value = config.get("model_id") if isinstance(config, dict) else None
    return value if isinstance(value, str) and value else "unknown"


def value_design(plan: Any, raw_listings: Any, locality: str | None) -> dict[str, Any]:
    """The whole valuation in code. Raises InvalidPlan or BadListings."""
    floors = floor_geoms(plan)
    design = features_of(floors)
    listings, rejected = parse_listings(raw_listings)
    return {
        "design": asdict(design),
        "locality": locality,
        "rent": estimate(listings, "rent", locality, design),
        "sale": estimate(listings, "sale", locality, design),
        "options": design_options(floors, design, listings, locality),
        "rejected_listings": rejected,
        "notes": list(NOTES),
    }


def handle(payload: Any, agent_factory: Callable[[list[Any]], Any] = build_agent) -> dict[str, Any]:
    """Validate the payload, value the design, and answer the question if there is one."""
    if not isinstance(payload, dict) or not isinstance(payload.get("plan"), dict):
        return _error("bad_request", "payload.plan must be a plan_json object")
    question = payload.get("question")
    if question is not None and (
        not isinstance(question, str) or not question.strip() or len(question) > MAX_QUESTION_CHARS
    ):
        return _error(
            "bad_request", f"payload.question must be 1 to {MAX_QUESTION_CHARS} characters"
        )
    locality = payload.get("locality")
    if locality is not None and (
        not isinstance(locality, str) or not locality.strip() or len(locality) > MAX_TEXT_CHARS
    ):
        return _error("bad_request", f"payload.locality must be 1 to {MAX_TEXT_CHARS} characters")
    try:
        out = value_design(
            payload["plan"], payload.get("listings"), locality.strip() if locality else None
        )
    except InvalidPlan as exc:
        return _error("plan_invalid", str(exc))
    except BadListings as exc:
        return _error("bad_request", f"payload.listings: {exc}")
    if question is None:
        return out

    try:
        agent = agent_factory([make_valuation_tool(out)])
    except Exception as exc:  # configuration: retrying cannot help
        logger.exception("valuation agent could not be built")
        out["answer_error"] = {
            "code": "model_not_configured",
            "message": f"the valuation model is not set up ({type(exc).__name__})",
            "retryable": False,
        }
        return out
    try:
        result = agent(question)
    except Exception as exc:  # throttling, access, timeouts: worth a retry
        logger.exception("valuation model call failed")
        out["answer_error"] = {
            "code": "model_unavailable",
            "message": f"the valuation model could not answer ({type(exc).__name__})",
            "retryable": True,
        }
        return out
    usage = result.metrics.accumulated_usage
    out.update(
        answer=str(result).strip(),
        usage={
            "input_tokens": usage.get("inputTokens", 0),
            "output_tokens": usage.get("outputTokens", 0),
            "total_tokens": usage.get("totalTokens", 0),
        },
        model_id=_model_id(agent),
    )
    return out


# Tests replace this to run without AWS.
agent_factory: Callable[[list[Any]], Any] = build_agent


@app.entrypoint
def invoke(payload: Any) -> dict[str, Any]:
    return handle(payload, agent_factory)


if __name__ == "__main__":
    app.run()
