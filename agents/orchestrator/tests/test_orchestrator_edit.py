"""F1.5 edits through the orchestrator runtime: straight to the Architect, no orchestrator model."""

from __future__ import annotations

import json

import pytest

from agents.architect import design as design_module
from agents.architect.decompile import plan_to_layout
from agents.architect.layout import compile_layout
from agents.architect.tests.layouts import two_bhk
from agents.common.testing import ScriptedModel
from agents.orchestrator.orchestrator import MAX_PLAN_JSON_BYTES, handle


def base_plan() -> dict:
    return compile_layout(two_bhk()).plan


def study_layout() -> dict:
    layout = plan_to_layout(base_plan())
    for room in layout["floors"][0]["rooms"]:
        if room["id"] == "bed1":
            room["type"] = "study"
    return layout


def no_orchestrator():
    raise AssertionError("edits must not build the orchestrator agent")


def test_an_edit_goes_straight_to_the_architect(monkeypatch):
    architect = ScriptedModel([{"text": json.dumps(study_layout())}], model_id="arch-model")
    monkeypatch.setattr(design_module, "model_provider", lambda: architect)
    out = handle(
        {"edit": {"plan_json": base_plan(), "instruction": "Make bed1 a study"}}, no_orchestrator
    )
    assert "error" not in out, out
    assert out["data_source"] == "model"
    assert out["model_id"] == "arch-model"
    assert {r["id"]: r["type"] for r in out["plan_json"]["floors"][0]["rooms"]}[
        "f0_bed1"
    ] == "study"
    assert set(out["usage"]) == {"input_tokens", "output_tokens", "total_tokens"}
    assert out["usage"]["total_tokens"] > 0


def test_without_an_architect_model_an_edit_is_unavailable():
    out = handle({"edit": {"plan_json": base_plan(), "instruction": "x"}}, no_orchestrator)
    assert out["error"]["code"] == "edit_unavailable"
    assert out["error"]["retryable"] is False


def test_a_failed_edit_is_retryable_and_reports_tokens(monkeypatch):
    bad = plan_to_layout(base_plan())
    bad["floors"][0]["rooms"][1]["x"] = 4.0
    architect = ScriptedModel([{"text": json.dumps(bad)}, {"text": json.dumps(bad)}])
    monkeypatch.setattr(design_module, "model_provider", lambda: architect)
    out = handle({"edit": {"plan_json": base_plan(), "instruction": "x"}}, no_orchestrator)
    assert out["error"]["code"] == "design_failed"
    assert out["error"]["retryable"] is True
    assert out["usage"]["total_tokens"] == 30


@pytest.mark.parametrize(
    "payload",
    [
        {"edit": None},
        {"edit": "make it bigger"},
        {"edit": {"plan_json": {}}},
        {"edit": {"instruction": "x"}},
        {"edit": {"plan_json": {}, "instruction": "x", "extra": 1}},
        {"edit": {"plan_json": [], "instruction": "x"}},
        {"edit": {"plan_json": {"units": "m", "floors": []}, "instruction": ""}},
        {"edit": {"plan_json": {"units": "m", "floors": []}, "instruction": 5}},
        {"edit": {"plan_json": {"units": "m", "floors": []}, "instruction": "x" * 4001}},
        {"edit": {"plan_json": {"pad": "x" * MAX_PLAN_JSON_BYTES}, "instruction": "x"}},
        {"edit": {"plan_json": {}, "instruction": "x"}, "brief": "also a brief"},
    ],
)
def test_bad_edit_payloads_are_refused_before_any_model(monkeypatch, payload):
    architect = ScriptedModel([])
    monkeypatch.setattr(design_module, "model_provider", lambda: architect)
    out = handle(payload, no_orchestrator)
    assert out["error"]["code"] == "bad_request", out
    assert architect.requests == []


def test_an_invalid_plan_is_refused_as_bad_base(monkeypatch):
    architect = ScriptedModel([])
    monkeypatch.setattr(design_module, "model_provider", lambda: architect)
    out = handle(
        {"edit": {"plan_json": {"units": "m", "floors": []}, "instruction": "x"}}, no_orchestrator
    )
    assert out["error"]["code"] == "bad_base"
    assert architect.requests == []
