"""Compliance agent: cited rule and Vastu findings for a plan, and answers about them.

Findings come only from ``checks.check`` (code), and each one carries its source, clause and
page. With a question, the model reads those findings through the ``get_findings`` tool and
explains them. The reply always carries the code's findings next to the model's text, so a
clause the model misquotes in prose never replaces the cited list.

Run locally (needs AWS credentials with Bedrock access and a model id):

    COMPLIANCE_MODEL_ID=<bedrock model id> AWS_REGION=ap-south-1 \\
        uv run python -m agents.compliance.agent

Payload ``{"plan": plan_json, "question"?: str}``.
- No question: ``{"findings": [...], "rules_checked": [...], "not_checked": [...],
  "sources": [...]}``; no model call. ``findings`` is the contract shape
  ``[{rule_source, clause, severity, message, element_ids}]``.
- With a question: the same, plus ``{"answer": str, "usage": {...}, "model_id": str}``. If the
  model fails, the findings still come back, with ``answer_error: {code, message, retryable}``
  in place of the answer: ``model_not_configured`` (retryable false) when the agent cannot be
  built, or ``model_unavailable`` (retryable true) when the model call fails. Both are logged.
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

from agents.compliance.checks import NOT_CHECKED, check, rules_checked
from agents.compliance.rules import sources
from agents.cost.boq import InvalidPlan

SYSTEM_PROMPT = (
    "You are Naksha's building-rules assistant for homes in Mumbai. You explain the findings "
    "for the user's house plan. Take every finding, clause and number from the get_findings "
    "tool and name the clause and page for each point you make; never add a rule, clause or "
    "limit that the tool did not give. DCPR 2034 findings are regulations; Vastu findings are "
    "traditional advice, so say so. If the tool does not cover what is asked (anything in "
    "not_checked), say it was not checked. Answer in a few short sentences."
)
MAX_QUESTION_CHARS = 2000
DEFAULT_REGION = "ap-south-1"
logger = logging.getLogger(__name__)

app = BedrockAgentCoreApp()


def _sources() -> list[dict[str, str]]:
    return [
        {"rule_source": s.short, "title": s.title, "url": s.url, "caveat": s.caveat}
        for s in sources()
    ]


def make_findings_tool(findings: list[dict[str, Any]]) -> Any:
    """The agent's only tool: the findings already computed for this request's plan."""

    @tool
    def get_findings() -> dict[str, Any]:
        """Rule and Vastu findings for the user's plan, each with its source, clause and page.

        Returns findings (rule_source, clause, severity, message, element_ids), the rules that
        were checked, what was not checked, and the sources with their caveats. Severity:
        blocking breaks a regulation, warning may break one or goes against Vastu advice,
        info is a Vastu preference.
        """
        return {
            "findings": findings,
            "rules_checked": rules_checked(),
            "not_checked": list(NOT_CHECKED),
            "sources": _sources(),
        }

    return get_findings


def build_agent(tools: list[Any]) -> Agent:
    """Build the real agent. The model id comes from the environment, never from code."""
    model_id = os.environ.get("COMPLIANCE_MODEL_ID", "").strip()
    if not model_id:
        raise RuntimeError("COMPLIANCE_MODEL_ID is not set")
    region = os.environ.get("AWS_REGION", DEFAULT_REGION)
    model = BedrockModel(model_id=model_id, region_name=region)
    return Agent(model=model, system_prompt=SYSTEM_PROMPT, tools=tools, callback_handler=None)


def _error(code: str, message: str, retryable: bool = False) -> dict[str, Any]:
    return {"error": {"code": code, "message": message, "retryable": retryable}}


def _model_id(agent: Any) -> str:
    config = getattr(getattr(agent, "model", None), "config", None)
    value = config.get("model_id") if isinstance(config, dict) else None
    return value if isinstance(value, str) and value else "unknown"


def handle(payload: Any, agent_factory: Callable[[list[Any]], Any] = build_agent) -> dict[str, Any]:
    """Validate the payload, check the plan, and answer the question if there is one."""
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

    try:
        findings = check(payload["plan"])
    except InvalidPlan as exc:
        return _error("plan_invalid", str(exc))

    out: dict[str, Any] = {
        "findings": findings,
        "rules_checked": rules_checked(),
        "not_checked": list(NOT_CHECKED),
        "sources": _sources(),
    }
    if question is None:
        return out

    # Model failures keep the findings and report the error. The client sees only the exception
    # type; the full exception goes to the logs.
    try:
        agent = agent_factory([make_findings_tool(findings)])
    except Exception as exc:  # configuration: retrying cannot help
        logger.exception("compliance agent could not be built")
        out["answer_error"] = {
            "code": "model_not_configured",
            "message": f"the rules model is not set up ({type(exc).__name__})",
            "retryable": False,
        }
        return out
    try:
        result = agent(question)
    except Exception as exc:  # throttling, access, timeouts: worth a retry
        logger.exception("compliance model call failed")
        out["answer_error"] = {
            "code": "model_unavailable",
            "message": f"the rules model could not answer ({type(exc).__name__})",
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
