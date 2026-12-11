# Naksha

Designs an Indian home from a spoken brief, then follows its construction: catches build mistakes from site photos and keeps material and labour costs honest. Runs on AWS with specialist agents on Amazon Bedrock AgentCore.

- Rules and architecture: [CLAUDE.md](CLAUDE.md)
- API and data contract: [CONTRACT.md](CONTRACT.md)
- Current work: [docs/initial-work.md](docs/initial-work.md)

## Getting started
Needs: git, [uv](https://docs.astral.sh/uv/), Node 22+.
```
git clone https://github.com/dhruvsharma06-web/naksha.git   # SHA-256 repo: always clone, never re-init
cd naksha
uv sync --group dev                 # Python 3.12 + all Python dependencies
uv run pytest                       # all Python tests
uv run python contracts/check_schemas.py
(cd infra && npm ci && npm test)    # CDK app tests
node dashboard/server.js            # optional: live agent dashboard on http://localhost:4545
```
Run the hello-world agent and the API smoke test (needs AWS credentials with Bedrock access):
```
ORCHESTRATOR_MODEL_ID=<model id> uv run python -m agents.orchestrator.hello_agent
NAKSHA_ENABLE_SMOKE=1 uv run uvicorn api.main:app --port 8000
curl -X POST localhost:8000/internal/smoke/hello -H "content-type: application/json" -d '{"prompt":"hello"}'
```
