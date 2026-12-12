# Orchestrator + Architect for AgentCore Runtime (POST /invocations, GET /ping on port 8080).
# AgentCore runs arm64 containers. Build context: the repo root (see infra/lib/agents-stack.ts).
# Pinned by digest (multi-arch index, checked 2026-12-12 on ECR Public and Docker Hub); bump on purpose.
FROM --platform=linux/arm64 public.ecr.aws/docker/library/python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016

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
