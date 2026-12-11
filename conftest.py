"""Shared test setup: tests never reach a real model, whatever the developer's shell has set."""

import pytest


@pytest.fixture(autouse=True)
def _no_real_models(monkeypatch):
    for name in ("ARCHITECT_MODEL_ID", "ORCHESTRATOR_MODEL_ID", "ORCHESTRATOR_RUNTIME_ARN"):
        monkeypatch.delenv(name, raising=False)
