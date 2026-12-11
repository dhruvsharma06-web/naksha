# Initial work (Stage 0: Setup & Contract)

Branch: `feat/dhruv-s0-setup` (Dhruv) and `feat/mate-s0-setup` (Teammate). Nothing merges to `main` without the other person's review and green CI.

## Already done (skeleton commit)
- [x] Folder layout: /agents (per-agent subfolders) /api /web /infra /contracts /rag /evals /fixtures /docs /dashboard
- [x] CLAUDE.md (architecture, rules, folder ownership, git notes)
- [x] CONTRACT.md v1.0
- [x] contracts/plan.schema.json (draft v1.0, from CONTRACT.md)
- [x] Multi-agent setup: `.claude/agents/*` (12 subagents + Opus lead, incl. Opus security-auditor), dashboard hooks in `.claude/settings.json`
- [x] Live agent dashboard (`dashboard/`), framework plan, session start prompt
- [x] .gitignore, .env.example, docs/decisions.md

## Dhruv: S0 to do
- [x] S0.1 CI in `.github/workflows/ci.yml`: ruff, pytest, schema check, gitleaks (passes locally; gitleaks only runs in CI)
- [ ] S0.1b Protect `main` on GitHub (needs Dhruv, after first push)
- [x] S0.2a CDK app in /infra with the NakshaBudget stack (alarms at 50/80/100% actual + 100% forecast); tests + synth pass offline; CI job added
- [ ] S0.2b Needs Dhruv's AWS account: install AWS CLI, IAM users for both, `cdk bootstrap`, deploy NakshaBudget, Bedrock model access, check AgentCore + models in ap-south-1 (record in decisions.md)
- [x] S0.3 `contracts/openapi.yaml` from CONTRACT.md, with field-by-field drift tests against CONTRACT.md
- [ ] S0.3b Review plan.schema.json, the openapi choices and docs/contract-change-requests.md with the teammate → CONTRACT.md v1.1
- [x] S0.4 F1.1 plan_json validator (`agents/common/plan_validator.py`): schema, ids/levels, geometry, openings, overlaps, reachability, size/number limits; tests on both fixture plans (`fixtures/plan_2bhk.json`, `fixtures/plan_g1_villa.json`)
- [x] S0.5a Hello-world Strands agent (`agents/orchestrator/hello_agent.py`) on the AgentCore Runtime contract, called from FastAPI (`POST /internal/smoke/hello`, off by default); end-to-end test with a fake model
- [ ] S0.5b Needs AWS: run with a real Bedrock model, deploy to AgentCore Runtime, record real latency and token cost
- [x] Python project setup: pyproject.toml + uv (Python 3.12), Makefile; one command: `uv sync --group dev`
- [x] Clean-clone check passed locally (fresh clone → `uv sync` + `npm ci` → all checks green)
- [ ] Teammate does the same on their machine → tag `sync-0`

## Teammate: S0 to do
- [ ] S0.1 Clone, run with one command; Next.js app skeleton in /web
- [ ] S0.2 Mumbai development rules PDF + two public Vastu guides into S3; check each licence
- [ ] S0.3 50-question RAG eval set in /evals/rag (question, expected clause, expected limit)
- [ ] S0.4 Fixtures with Dhruv: plan_2bhk.json, plan_g1_villa.json, findings_sample.json, deviation_sample.json, boq_sample.json, quote_sample.json
- [ ] Check: eval set committed; web app loads; fixtures validate against the contract

## Both
- [ ] Read the hackathon rules: deadline, tracks, judging criteria, deliverables, AI-disclosure rule
- [ ] Start asking for a pilot construction site
- [ ] Agree the daily sync time and the weekly demo day
