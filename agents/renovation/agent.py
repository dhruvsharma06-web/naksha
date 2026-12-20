"""Renovation agent: sketch an existing home, read room photos, price the owner's changes (F9).

Plans and prices come only from code (``sketch`` and ``pricing``); photo notes come from a vision
model and are labelled as its reading. With a question, a text model reads the result through
the ``get_renovation`` tool and explains it; the reply always carries the code's numbers.

Run locally (needs AWS credentials with Bedrock and S3 access and a model id):

    RENOVATION_MODEL_ID=<bedrock model id> AWS_REGION=ap-south-1 \
        uv run python -m agents.renovation.agent

Payload: ``{"sketch": {...}}`` or ``{"plan": plan_json}``, then optional ``"changes": [...]``,
``"photos": [...]`` and ``"question": str``.
- Always: ``{"plan", "valid", "validation", "warnings", "notes"}``; from a sketch also
  ``"room_names"``.
- With changes: ``"pricing": {lines, not_priced, totals, notes}``.
- With photos: ``"photo_notes": [{room, key, notes[]}]`` or ``"photo_error"``.
- With a question: ``"answer", "usage", "model_id"`` or ``"answer_error"``.
- Bad input: ``{"error": {"code", "message", "retryable"}}``, code ``bad_request`` or
  ``plan_invalid``.

The Architect agent's proposed changes (Dhruv) can feed ``changes`` later; for now the owner
enters them.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable
from typing import Any

from bedrock_agentcore.runtime import BedrockAgentCoreApp
from strands import Agent, tool
from strands.models import BedrockModel

from agents.common.plan_validator import validate_plan
from agents.renovation.photos import DISCLAIMER, PhotoError, make_photo_reader, parse_photos
from agents.renovation.pricing import BadChanges, price_changes
from agents.renovation.sketch import BadSketch, draft_plan

SYSTEM_PROMPT = (
    "You are Naksha's renovation assistant for homes in India. Take every size, quantity and "
    "price from the get_renovation tool; never estimate or invent them. Give prices as the "
    "low to high range with the schedule of rates they come from. Say which changes are not "
    "priced and why. Photo notes are a model's reading of photos, not an inspection: say so if "
    "you use them. Answer in a few short sentences."
)
MAX_QUESTION_CHARS = 2000
DEFAULT_REGION = "ap-south-1"
logger = logging.getLogger(__name__)

app = BedrockAgentCoreApp()
PhotoReader = Callable[[dict[str, str], str], dict[str, Any]]


def make_renovation_tool(result: dict[str, Any]) -> Any:
    @tool
    def get_renovation() -> dict[str, Any]:
        """The renovation result for the user's home: the draft plan with its checks, the priced
        changes (rupees, with schedule of rates citations) and any photo notes.
        """
        return result

    return get_renovation


def build_agent(tools: list[Any]) -> Agent:
    model_id = os.environ.get("RENOVATION_MODEL_ID", "").strip()
    if not model_id:
        raise RuntimeError("RENOVATION_MODEL_ID is not set")
    region = os.environ.get("AWS_REGION", DEFAULT_REGION)
    model = BedrockModel(model_id=model_id, region_name=region)
    return Agent(model=model, system_prompt=SYSTEM_PROMPT, tools=tools, callback_handler=None)


def _error(code: str, message: str, retryable: bool = False) -> dict[str, Any]:
    return {"error": {"code": code, "message": message, "retryable": retryable}}


def _model_id(agent: Any) -> str:
    config = getattr(getattr(agent, "model", None), "config", None)
    value = config.get("model_id") if isinstance(config, dict) else None
    return value if isinstance(value, str) and value else "unknown"


def _plan_part(payload: dict[str, Any]) -> dict[str, Any]:
    """The draft from a sketch, or the given plan with its validation. Raises on bad input."""
    if "sketch" in payload:
        return draft_plan(payload["sketch"])
    result = validate_plan(payload["plan"])
    if not result.ok:
        raise ValueError("; ".join(i.message for i in result.errors[:5]))
    return {
        "plan": payload["plan"],
        "valid": True,
        "validation": {
            "errors": [],
            "warnings": [{"code": i.code, "message": i.message} for i in result.warnings],
        },
        "warnings": [],
        "notes": [],
    }


def _read_photos(raw: Any, out: dict[str, Any], read_photo: PhotoReader | None) -> None:
    rooms = {r["id"]: r for f in out["plan"]["floors"] for r in f["rooms"]}
    try:
        photos = parse_photos(raw, set(rooms))
        if read_photo is None:
            raise PhotoError("not_configured", "reading photos needs the live photo model")
        results = []
        for p in photos:
            read = read_photo(p, rooms[p["room"]]["type"])
            results.append({"room": p["room"], "key": p["key"], **read})
    except PhotoError as exc:
        out["photo_error"] = {"code": exc.code, "message": str(exc), "retryable": exc.retryable}
        return
    out["photo_notes"] = results
    out["notes"].append(DISCLAIMER)


def handle(
    payload: Any,
    agent_factory: Callable[[list[Any]], Any] = build_agent,
    read_photo: PhotoReader | None = None,
) -> dict[str, Any]:
    if not isinstance(payload, dict) or (
        not isinstance(payload.get("plan"), dict) and "sketch" not in payload
    ):
        return _error("bad_request", "payload needs a sketch or a plan_json object as plan")
    if "sketch" in payload and "plan" in payload:
        return _error("bad_request", "send a sketch or a plan, not both")
    question = payload.get("question")
    if question is not None and (
        not isinstance(question, str) or not question.strip() or len(question) > MAX_QUESTION_CHARS
    ):
        return _error(
            "bad_request", f"payload.question must be 1 to {MAX_QUESTION_CHARS} characters"
        )
    try:
        out = _plan_part(payload)
    except BadSketch as exc:
        return _error("bad_request", f"payload.sketch: {exc}")
    except ValueError as exc:
        return _error("plan_invalid", str(exc))

    if payload.get("changes") is not None:
        try:
            out["pricing"] = price_changes(out["plan"], payload["changes"])
        except BadChanges as exc:
            return _error("bad_request", f"payload.{exc}")
    if payload.get("photos") is not None:
        _read_photos(payload["photos"], out, read_photo)
    if question is None:
        return out

    try:
        agent = agent_factory([make_renovation_tool(out)])
    except Exception as exc:
        logger.exception("renovation agent could not be built")
        out["answer_error"] = {
            "code": "model_not_configured",
            "message": f"the renovation model is not set up ({type(exc).__name__})",
            "retryable": False,
        }
        return out
    try:
        result = agent(question)
    except Exception as exc:
        logger.exception("renovation model call failed")
        out["answer_error"] = {
            "code": "model_unavailable",
            "message": f"the renovation model could not answer ({type(exc).__name__})",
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


def _live_photo_reader() -> PhotoReader | None:
    try:
        return make_photo_reader()
    except PhotoError:
        return None


# Tests replace these to run without AWS.
agent_factory: Callable[[list[Any]], Any] = build_agent
photo_reader_factory: Callable[[], PhotoReader | None] = _live_photo_reader


@app.entrypoint
def invoke(payload: Any) -> dict[str, Any]:
    needs_photos = isinstance(payload, dict) and payload.get("photos") is not None
    return handle(payload, agent_factory, photo_reader_factory() if needs_photos else None)


if __name__ == "__main__":
    app.run()
