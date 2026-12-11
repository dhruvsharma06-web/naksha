# Naksha
Agentic AI platform: Indian home design + construction monitoring. Runs on AWS.

## Architecture
- Agents: Strands Agents SDK on Amazon Bedrock AgentCore (Python 3.12)
- API: API Gateway + FastAPI on ECS Fargate; long jobs on Step Functions
- Data: Aurora PostgreSQL, S3, Bedrock Knowledge Bases
- Front end: Next.js + TypeScript + Three.js, hosted on Amplify
- Infra: AWS CDK (TypeScript) in /infra
- Messaging: AWS End User Messaging (WhatsApp)

## Rules
- plan_json (contracts/plan.schema.json) is the source of truth; validate every write.
- API changes start in contracts/openapi.yaml, then code. CONTRACT.md is edited only by the Integration lead (Dhruv).
- Never send a message to a contractor or vendor without an approval record (`request_owner_approval`).
- No secrets in code: names in .env.example, values in AWS Secrets Manager.
- Every agent tool has a unit test; every rule or care finding carries a citation. No citation, no finding.
- Never present mock data as real; never claim a check passed that was not run.
- Never commit, push or deploy without asking the human.
- Commit messages, PRs and repo files carry no AI co-author lines and no mention of the AI tool.
- Edit only your owned folders (see below); request contract changes, never make them.

## Folder ownership
| Person | Folders | Branch prefix |
|---|---|---|
| Dhruv | /infra, /agents/orchestrator, /agents/architect, /agents/site_watch, /agents/time_care, /agents/site_analyst, /agents/common, /api, /contracts, /dashboard | feat/dhruv- |
| Teammate | /web, /agents/compliance, /agents/cost, /agents/valuation, /rag, /evals/rag | feat/mate- |
| Shared (PR reviewed by the other) | /docs, /fixtures, /evals, /agents/renovation | feat/shared- |

## Multi-agent workflow
- Lead (Opus) plans and decides; subagents in `.claude/agents/` do bounded tasks. See `docs/agent-framework-plan.md`.
- Session start prompt: `docs/session-start-prompt.md`.
- Live agent dashboard: `node dashboard/server.js` → http://localhost:4545

## Folders
/agents /api /web /infra /contracts /rag /evals /fixtures /docs /dashboard

## Git
- Repo uses SHA-256 object format. Clone with `git clone`; never `git init` a fresh copy and push.
- `main` is protected; work on feature branches, PR reviewed by the other person, CI green before merge.
