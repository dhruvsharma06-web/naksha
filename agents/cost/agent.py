"""Cost agent: the bill of quantities (BOQ) for a plan, and answers about it.

Numbers come only from ``boq.takeoff`` (code). With a question, the model reads those numbers
through the ``get_boq`` tool and explains them. The reply always carries the code's BOQ lines next
to the model's text, so a number the model gets wrong in prose never replaces the table.

Run locally (needs AWS credentials with Bedrock access and a model id):

    COST_MODEL_ID=<bedrock model id> AWS_REGION=ap-south-1 uv run python -m agents.cost.agent

Payload ``{"plan": plan_json, "question"?: str, "quote"?: {...}, "city"?: str}``.
- No question: ``{"boq": [...], "assumptions": [...], "not_measured": [...]}``; no model call.
- With a quote (``{quote_id?, vendor?, lines: [{line_no, description, unit, quantity, rate_inr,
  amount_inr?}]}``, for example from ``quotes.lines_from_textract``): also ``quote_check`` from
  ``quotes.check_quote`` and ``counter_offer``, a draft from ``negotiation.draft_counter_offer``
  (or null when no line is above range). The draft is never sent from here: it waits for the
  owner's approval. ``city`` defaults to mumbai, the only city with rates so far.
- A quote may name a document instead of lines: ``{"quote": {"document": {"bucket", "key"}}}``.
  It is read with Textract (``textract.read_quote_document``) and the reply adds
  ``quote_document: {pages, partial, lines_read}``. A file that cannot be read returns
  ``{"error": ...}`` with the reader's code (``bad_document``, ``no_quote_table``,
  ``document_unreadable``, an AWS code) and its retryable flag.
- With a question: the same, plus ``{"answer": str, "usage": {...}, "model_id": str}``. If the
  model fails, the BOQ still comes back, with ``answer_error: {code, message, retryable}`` in
  place of the answer: ``model_not_configured`` (retryable false) when the agent cannot be built,
  for example COST_MODEL_ID is missing, or ``model_unavailable`` (retryable true) when the model
  call fails. Both are logged with the exception.
- Bad input: ``{"error": {"code", "message", "retryable"}}`` with code ``bad_request`` or
  ``plan_invalid``.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable
from typing import Any

from bedrock_agentcore.runtime import BedrockAgentCoreApp
from strands import Agent, tool
from strands.models import BedrockModel

from agents.cost.boq import NOT_MEASURED, InvalidPlan, assumptions, takeoff
from agents.cost.negotiation import draft_counter_offer
from agents.cost.quotes import BadQuote, check_quote
from agents.cost.textract import QuoteReadError, default_client, read_quote_document

SYSTEM_PROMPT = (
    "You are Naksha's cost assistant for homes in India. You answer questions about the bill of "
    "quantities (BOQ) of the user's house plan. Take every number from the get_boq tool; never "
    "estimate, round differently or invent quantities, rates or prices. Name the assumptions a "
    "number depends on. If the BOQ does not cover what is asked (prices, foundations, anything in "
    "not_measured), say so plainly. When a quote was checked, take every rate, gap and benchmark "
    "from the get_quote_check tool and name the benchmark's source. Never say a message was or "
    "will be sent: the owner approves every message first. Answer in a few short sentences."
)
MAX_CITY_CHARS = 60
MAX_QUESTION_CHARS = 2000
logger = logging.getLogger(__name__)
DEFAULT_REGION = "ap-south-1"

app = BedrockAgentCoreApp()


def make_boq_tool(lines: list[dict[str, Any]]) -> Any:
    """The agent's only tool: the BOQ already computed for this request's plan."""

    @tool
    def get_boq() -> dict[str, Any]:
        """Bill of quantities for the user's plan.

        Returns lines (item, unit, quantity, stage), the assumptions behind them, and what the
        takeoff does not measure yet. Units: m2 area, m3 volume, nos count.
        """
        return {"lines": lines, "assumptions": assumptions(), "not_measured": list(NOT_MEASURED)}

    return get_boq


def make_quote_tool(check: dict[str, Any], offer: dict[str, Any] | None) -> Any:
    """The checked quote for this request, when the payload carried one."""

    @tool
    def get_quote_check() -> dict[str, Any]:
        """The contractor's quote checked line by line against the BOQ and market benchmarks.

        Each line has a status (above_range, within_range, below_range, no_match, no_benchmark,
        not_in_boq, unit_mismatch, bad_line), the benchmark range and source, the gap in rupees
        and percent for lines above range, and a quantity check against the BOQ. counter_offer is
        an unsent draft that the owner must approve.
        """
        return {"quote_check": check, "counter_offer": offer}

    return get_quote_check


def build_agent(tools: list[Any]) -> Agent:
    """Build the real agent. The model id comes from the environment, never from code."""
    model_id = os.environ.get("COST_MODEL_ID", "").strip()
    if not model_id:
        raise RuntimeError("COST_MODEL_ID is not set")
    region = os.environ.get("AWS_REGION", DEFAULT_REGION)
    model = BedrockModel(model_id=model_id, region_name=region)
    return Agent(model=model, system_prompt=SYSTEM_PROMPT, tools=tools, callback_handler=None)


def _error(code: str, message: str, retryable: bool = False) -> dict[str, Any]:
    return {"error": {"code": code, "message": message, "retryable": retryable}}


def _model_id(agent: Any) -> str:
    config = getattr(getattr(agent, "model", None), "config", None)
    value = config.get("model_id") if isinstance(config, dict) else None
    return value if isinstance(value, str) and value else "unknown"


DocumentReader = Callable[[str, str], dict[str, Any]]


def handle(
    payload: Any,
    agent_factory: Callable[[list[Any]], Any] = build_agent,
    read_document: DocumentReader | None = None,
) -> dict[str, Any]:
    """Validate the payload, compute the BOQ, and answer the question if there is one.

    ``read_document(bucket, key)`` reads a quote file into lines (Textract in production).
    """
    if not isinstance(payload, dict) or not isinstance(payload.get("plan"), dict):
        return _error("bad_request", "payload.plan must be a plan_json object")
    question = payload.get("question")
    if question is not None:
        if not isinstance(question, str) or not question.strip():
            return _error("bad_request", "payload.question must be a non-empty string")
        if len(question) > MAX_QUESTION_CHARS:
            return _error(
                "bad_request", f"payload.question is longer than {MAX_QUESTION_CHARS} characters"
            )

    quote = payload.get("quote")
    if quote is not None and not isinstance(quote, dict):
        return _error("bad_request", "payload.quote must be an object")
    city = payload.get("city", "mumbai")
    if not isinstance(city, str) or not city.strip() or len(city) > MAX_CITY_CHARS:
        return _error("bad_request", "payload.city must be a short non-empty string")

    try:
        lines = takeoff(payload["plan"])
    except InvalidPlan as exc:
        return _error("plan_invalid", str(exc))

    out: dict[str, Any] = {
        "boq": lines,
        "assumptions": assumptions(),
        "not_measured": list(NOT_MEASURED),
    }
    tools = [make_boq_tool(lines)]
    if quote is not None and "lines" not in quote and isinstance(quote.get("document"), dict):
        if read_document is None:
            return _error("not_configured", "reading quote documents is not set up here")
        doc = quote["document"]
        try:
            read = read_document(doc.get("bucket"), doc.get("key"))
        except QuoteReadError as exc:
            logger.warning("quote document not read: %s", exc.code)
            return _error(exc.code, str(exc), exc.retryable)
        quote = {**{k: v for k, v in quote.items() if k != "document"}, "lines": read["lines"]}
        out["quote_document"] = {
            "pages": read["pages"],
            "partial": read["partial"],
            "lines_read": len(read["lines"]),
        }
    if quote is not None:
        try:
            check = check_quote(quote, lines, city.strip().lower())
        except BadQuote as exc:
            return _error("bad_request", f"payload.quote: {exc}")
        offer = draft_counter_offer(check)
        out.update(quote_check=check, counter_offer=offer)
        tools.append(make_quote_tool(check, offer))
    if question is None:
        return out

    # Model failures keep the BOQ and report the error. The client sees only the exception type;
    # the full exception goes to the logs.
    try:
        agent = agent_factory(tools)
    except Exception as exc:  # configuration: retrying cannot help
        logger.exception("cost agent could not be built")
        out["answer_error"] = {
            "code": "model_not_configured",
            "message": f"the cost model is not set up ({type(exc).__name__})",
            "retryable": False,
        }
        return out
    try:
        result = agent(question)
    except Exception as exc:  # throttling, access, timeouts: worth a retry
        logger.exception("cost model call failed")
        out["answer_error"] = {
            "code": "model_unavailable",
            "message": f"the cost model could not answer ({type(exc).__name__})",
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
    return handle(payload, agent_factory, _read_with_textract)


def _read_with_textract(bucket: str, key: str) -> dict[str, Any]:
    return read_quote_document(bucket, key, default_client())


if __name__ == "__main__":
    app.run()
