> Proposal for the repo-root README.md. Dhruv owns that file and decides; nothing here is applied.

# Naksha

Every AI tool stops when the drawing is done. Naksha follows your house until the keys are in your hand. It designs an Indian home from a brief, checks it against building rules and Vastu with cited findings, then follows the build: site photos against the 3D model, and quotes against market rates. It is designed to run on AWS with specialist agents on Amazon Bedrock AgentCore.

Status: the web app runs locally in sample mode on fixture data. The AWS deployment, the live agents and a real-site pilot are not done.

## Features and status

| Feature | Status |
|---|---|
| Plan as exact-measurement plan_json, schema and geometry checks | Built (contract, validator, browser check) |
| 2D plan, 3D house, walk mode, plan editor | Built in the web app; shown on sample plans |
| Rule and Vastu check with citations | Checks built and shown on sample plans; the product retriever is waiting on AWS (offline BM25 baseline: 40/50, 80%, 2026-12-13) |
| BOQ, quote check, counter-offer draft, budget by stage | Built, shown on sample data; sending needs owner approval and the live API |
| Rent and resale ranges | Built, sample listings only |
| Site Watch deviations and site photo upload | Screen built, sample data; agent and upload waiting on AWS |
| Time and care planner | Page built; no sample data yet; agent waiting on AWS |
| Design Studio (restyle, recolour, palette, exterior) and plan import from a drawing | Previews only; waiting on contract changes CR-15, CR-16, CR-17 and AWS |
| Brief to plan, Plot Scan, WhatsApp, sign-in | Waiting on AWS and the backend |

## Architecture

Clients go through Cognito and API Gateway to a FastAPI service on ECS Fargate. Long jobs run as Step Functions workflows that call agents (Strands Agents SDK) on Amazon Bedrock AgentCore. Bedrock models, Knowledge Bases and Textract do the reasoning, retrieval and quote reading; Aurora PostgreSQL and S3 hold the data; End User Messaging sends WhatsApp alerts; the web app is Next.js on Amplify; one CDK app describes it. This is the design in the requirements document; it is not deployed yet.

## Repo layout

| Folder | Holds | Owner |
|---|---|---|
| `/infra`, `/api`, `/contracts`, `/dashboard` | CDK app, FastAPI service, plan and API contracts, agent dashboard | Dhruv |
| `/agents/orchestrator`, `/agents/architect`, `/agents/site_watch`, `/agents/time_care`, `/agents/site_analyst`, `/agents/common` | Orchestrator and its specialist agents, shared code | Dhruv |
| `/web` | Next.js app | Teammate |
| `/agents/compliance`, `/agents/cost`, `/agents/valuation`, `/rag`, `/evals/rag` | Rule check, cost, valuation, rule sources, retrieval eval | Teammate |
| `/docs`, `/fixtures`, `/evals`, `/agents/renovation` | Notes, sample data, evals, renovation agent | Shared, PR reviewed by the other |

## Quick start

Needs git, [uv](https://docs.astral.sh/uv/) and Node 22+.

```
uv sync --group dev          # Python 3.12 and dependencies
uv run pytest                # Python tests
cd web
npm ci
npm run dev                  # sample mode: no backend needed
```

Open http://localhost:3000. Without `NEXT_PUBLIC_API_URL` every page shows a SAMPLE DATA banner.

## Checks

- Python, from the root: `uv run pytest`, `uv run ruff check .`, `uv run ruff format --check .`, `uv run python contracts/check_schemas.py`, or `make check`.
- Web, from `/web`: `npm run lint`, `npm run typecheck`, `npx vitest run`, `npm run build`, `npx playwright test --trace off`.
- Counts from a local run on 2026-12-19: 346 Python tests, 197 web unit tests, 79 browser tests, all passing. Replace these when the numbers change.

## Honesty rules

- Never present sample data as real. Fixtures are labelled, and the web app shows a SAMPLE DATA banner in sample mode.
- Success metrics are targets until measured on real data.
- Every rule or care finding carries a citation. No citation, no finding.
- No message goes to a contractor or vendor without the owner's approval (`request_owner_approval`).
- plan_json is the source of truth; every write is validated.
- Never claim a check passed that was not run.

## More

- Rules and architecture: `CLAUDE.md`
- API and data contract: `CONTRACT.md`
- Front-end security: `web/SECURITY.md`
- Web app: `web/README.md`
