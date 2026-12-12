# Naksha API (FastAPI) for ECS Fargate. Build context: the repo root (see infra/lib/api-stack.ts).
# One process, one worker: Stage 1 keeps projects and jobs in memory (api/store.py, api/jobs.py).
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

# The API, the agent code it imports (plan validator, follow-up questions), the contract and fixtures.
COPY api ./api
COPY agents ./agents
COPY contracts ./contracts
COPY fixtures ./fixtures

RUN useradd --uid 10001 --no-create-home naksha
USER 10001

EXPOSE 8000
CMD ["/app/.venv/bin/uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--no-proxy-headers"]
