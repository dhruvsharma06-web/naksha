# Orchestrator + Architect for AgentCore Runtime (POST /invocations, GET /ping on port 8080).
# AgentCore runs arm64 containers. Build context: the repo root (see infra/lib/agents-stack.ts).
FROM --platform=linux/arm64 public.ecr.aws/docker/library/python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

RUN pip install --no-cache-dir uv==0.13.7

WORKDIR /app

# Dependencies first, exactly as locked, without dev tools.
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project

# Only what the agents read at run time: their code, the plan schema and the sample plans.
COPY agents ./agents
COPY contracts ./contracts
COPY fixtures ./fixtures

RUN useradd --uid 10001 --no-create-home agent
USER 10001

EXPOSE 8080
CMD ["/app/.venv/bin/python", "-m", "agents.orchestrator.app"]
