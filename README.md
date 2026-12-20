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
Run the API locally (Stage 1: served from fixtures; every response says `X-Naksha-Data-Source: fixture`):
```
NAKSHA_ENV=local NAKSHA_DEV_AUTH=1 NAKSHA_CORS_ORIGINS=http://localhost:3000 uv run uvicorn api.main:app --port 8000
TOKEN=dev-alice   # local dev token, see api/auth.py
curl -X POST localhost:8000/projects -H "Authorization: Bearer $TOKEN"
```
`dev-<name>` tokens require `NAKSHA_DEV_AUTH=1` and `NAKSHA_ENV=local` or `test`. Real sign-in uses a Cognito ID token and `COGNITO_USER_POOL_ID` and `COGNITO_CLIENT_ID` from the `NakshaAuth` stack. Job updates use WebSocket `/ws` (protocol in `api/ws.py`).

Run the orchestrator agent and point the API at it (needs AWS credentials with Bedrock access):
```
ORCHESTRATOR_MODEL_ID=<model id> uv run python -m agents.orchestrator.app            # port 8080
ORCHESTRATOR_URL=http://localhost:8080 NAKSHA_ENV=local NAKSHA_DEV_AUTH=1 uv run uvicorn api.main:app --port 8000
```

Run the hello-world agent and the API smoke test (needs AWS credentials with Bedrock access):
```
ORCHESTRATOR_MODEL_ID=<model id> uv run python -m agents.orchestrator.hello_agent
NAKSHA_ENABLE_SMOKE=1 uv run uvicorn api.main:app --port 8000
curl -X POST localhost:8000/internal/smoke/hello -H "content-type: application/json" -d '{"prompt":"hello"}'
```

## Deploying (needs AWS credentials, `cdk bootstrap` once, and Docker for the two images)
Every stack costs money while it exists; deploy only what you are testing and `cdk destroy` it after.
```
cd infra && npm ci && npm run build
B="-c monthlyBudgetUsd=<usd> -c budgetEmail=<email>"        # every cdk command needs the budget values
M="-c orchestratorModelId=<id> -c architectModelId=<id>"
npx cdk deploy NakshaBudget $B
npx cdk deploy NakshaAuth $B                                # Cognito phone sign-in
npx cdk deploy NakshaAgents $B $M
npx cdk bootstrap aws://<account>/us-east-1                # once: the API WAF lives in us-east-1
npx cdk deploy NakshaApiEdge NakshaData NakshaApi $B $M -c api=1 -c corsOrigins=https://<web app origin>   # prints ApiUrl
```
`NakshaAgents` exists only when the model ids are given, and `NakshaApiEdge` (WAF), `NakshaData` (site photos bucket) and `NakshaApi` only with `-c api=1` (about USD 38/month while deployed; the bucket costs only what it stores). `NakshaData` keeps its bucket when the stack is destroyed: delete the bucket by hand only when its photos are no longer needed. Without model ids the API serves labelled fixture plans.
