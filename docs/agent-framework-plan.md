# Naksha multi-agent coding framework: plan

## 1. Shape

One **lead agent (Opus 5.5)** thinks and decides. A pool of **worker agents (Sonnet 5.5 / Haiku 5.5)** runs small, bounded tasks at the same time. Workers never make architecture decisions. They do their task, run its check, and report back.

```
                         ┌──────────────────────────┐
   Dhruv  ─────────────▶ │  LEAD  (Opus 5.5)        │  research · architecture · plan
                         │  owns task graph, merges │  contract decisions · final review
                         └────────────┬─────────────┘
              fan-out (parallel)      │       fan-in (reports + diffs)
   ┌──────────┬──────────┬────────────┼───────────┬────────────┬────────────┐
   ▼          ▼          ▼            ▼           ▼            ▼            ▼
 Researcher  Backend    Core-logic   Frontend    Frontend     Reviewer     Infra
 (Haiku)     (Sonnet)   (Sonnet)     (Sonnet)    Tester       (Sonnet)     (Sonnet)
                                                 (Haiku)
   + Test-runner (Haiku) · Doc-writer (Haiku) · Security (Sonnet, before merge)
```

## 2. Roles

| Agent | Model | Job | Tools | Owns (PRD folders) |
|---|---|---|---|---|
| **Lead / Architect** | Opus 5.5 | Reads PRD and CONTRACT.md, does the research synthesis, writes the plan, splits a stage into micro-tasks, settles conflicts, merges, writes the stage report | all | everything (decides) |
| **Researcher** | Haiku 5.5 | Looks up docs and APIs (Strands, AgentCore, Bedrock KB, Textract) and returns short answers with links | Read, Grep, WebSearch, WebFetch | none (read-only) |
| **Backend dev** | Sonnet 5.5 | FastAPI endpoints, job pattern, WebSocket, Aurora models | Read, Edit, Write, Bash | /api |
| **Core-logic dev** | Sonnet 5.5 | plan_json validator, geometry, BOQ maths, stage-duration maths, Site Watch compare logic | Read, Edit, Write, Bash | /agents/*, /contracts (validator only) |
| **Agent dev** | Sonnet 5.5 | Strands agents, tools, AgentCore deploy configs | Read, Edit, Write, Bash | /agents/orchestrator, architect, site_watch, time_care |
| **Infra dev** | Sonnet 5.5 | CDK stacks, IAM, budgets | Read, Edit, Write, Bash | /infra |
| **Frontend dev** | Sonnet 5.5 | Next.js screens, Three.js view (teammate's side: the same role in their setup) | Read, Edit, Write, Bash | /web |
| **Frontend tester** | Haiku 5.5 | Playwright journeys, screenshots, a11y smoke | Bash, Read, Playwright | /web/e2e |
| **Test-runner** | Haiku 5.5 | Runs pytest/ruff/vitest/schema checks; reports failures with file:line; never edits | Bash, Read | none |
| **Code reviewer** | Sonnet 5.5 | Reviews each diff for bugs, contract drift and PRD rules (citations, approval tool, no secrets) | Read, Grep, Bash (git diff) | none (read-only) |
| **Security reviewer** | Sonnet 5.5 | Gate before merge: IAM scope, presigned URLs, injection, secrets | Read, Grep, Bash | none |
| **Doc-writer** | Haiku 5.5 | decisions.md entries, README sections, stage-report draft | Read, Write | /docs |

**Rule of thumb for model choice.** Opus decides, Sonnet writes code that matters, and Haiku does lookups, runs and mechanical edits. If a Haiku task fails twice, it moves up to Sonnet. If a Sonnet task needs a design choice, it goes back to the lead and is not guessed.

## 3. Delegation protocol (lead → worker)

Every micro-task the lead sends has the same fields, so workers start cold without needing the whole conversation:

```yaml
task_id: S0.4-b
role: core-logic
model: sonnet
goal: "plan_json validator rejects overlapping rooms"
inputs: [contracts/plan.schema.json, fixtures/plan_2bhk.json]
write_scope: [agents/common/validator.py, agents/common/tests/test_validator.py]   # nothing else
done_when: "pytest agents/common/tests/test_validator.py passes; both fixtures valid; overlap fixture rejected"
budget: {max_tokens: 60000, max_minutes: 10}
report: "diff summary, test output, open questions"
```

Rules:
1. **Disjoint write scopes.** Two parallel tasks never write the same file. The lead checks this before fanning out. If two tasks must write the same file, they run one after the other.
2. **Each task has a check.** "Done" means the `done_when` command ran and passed. The test-runner confirms it, and the worker's own report is not enough.
3. **Workers ask, they don't decide.** Contract or architecture questions go back to the lead as `open_questions`.
4. **Approval gates stay human.** No commit, push or deploy without Dhruv. These steps appear on the dashboard as "waiting for owner".

## 4. One stage, step by step

1. **Plan (Opus):** read the stage from the master prompt and build a task graph (a DAG) with dependencies.
2. **Research wave (Haiku ×N, parallel):** answer unknowns, for example "is AgentCore in ap-south-1?".
3. **Build wave (Sonnet ×N, parallel):** independent tasks with disjoint scopes.
4. **Verify wave (Haiku test-runner + frontend tester, parallel).**
5. **Review wave (Sonnet reviewer + security, parallel)** on the combined diff.
6. **Fix loop:** findings become new micro-tasks, at most 2 rounds, then the lead takes over.
7. **Merge and report (Opus):** stage report, decisions.md entry, then stop for "next stage".

Example for S0: (S0.3 openapi.yaml ∥ S0.3 plan.schema.json ∥ S0.1 CI workflow ∥ S0.2 CDK budgets stack) → S0.4 validator (needs the schema) → test-runner → reviewer.

## 5. How it runs in Claude Code

- Main session = Lead, started with `claude --model claude-opus-5-5`.
- Workers = subagent files in `.claude/agents/<role>.md`, each with `model: sonnet` or `model: haiku`, a tool allowlist and a short system prompt holding the delegation rules above.
- Parallelism = the lead sends several Agent calls in one message. Tasks that need separate branches use `isolation: worktree`.
- Telemetry = Claude Code **hooks** (`PreToolUse` on Agent, `SubagentStop`, `PostToolUse`, `Stop`) run `dashboard/hook.js`, which appends events to `dashboard/events.jsonl`. The dashboard streams that file.

## 5b. Quality comes first (non-negotiable)

Splitting work across cheaper models must never lower the quality of what ships. When cost and quality conflict, quality wins.

1. **Opus owns the critical path.** Opus writes the core design of the parts the demo and the PRD metrics depend on, or rewrites the worker's version line by line: the plan_json schema and validator, the design loop, the Site Watch compare and severity logic, the citation rule (no citation, no finding), `request_owner_approval`, and the CONTRACT/OpenAPI files. Workers only fill in around them.
2. **Haiku never writes production code.** It researches, runs commands, writes test scaffolds and drafts docs. Production code comes from Sonnet or Opus.
3. **Two reviews before anything counts as done:** the Sonnet reviewer (with the security reviewer for anything touching auth, IAM, S3 or messaging), then an **Opus read of the combined diff**. Neither can be skipped to save tokens.
4. **Hitting the budget is not a reason to cut corners.** When a task reaches its token budget, it stops and goes back to the lead, who re-plans or escalates the model. Nobody trims tests or accepts a half answer.
5. **Moving up a model is automatic:** Haiku → Sonnet after 2 failures, Sonnet → Opus after 2 failures or on any design question.
6. **Proof, not claims.** Done = the `done_when` command was run by the test-runner and passed. PRD gates (G1/G2/G3, the RAG eval at 90% or more, Site Watch at 80% or more with under 1 false alarm per 10 photos) are measured, never assumed.
7. **Parallel only when it's safe.** Tasks that share a file, or where one needs another's output, run one after the other. Speed never overrides correctness.
8. **Single source of truth.** Every worker reads CONTRACT.md and plan.schema.json. Any change to them goes through the lead, then Dhruv.
9. **Integration check every wave:** the lead runs the full test suite and the walking-skeleton journey after merging a wave, not only the tests of each task.
10. **PRD rules apply to every agent:** no secrets in code, no mock data shown as real, no commit/push/deploy without Dhruv, no AI co-author lines or AI mentions in commits or files.

## 6. Cost control

- Prices live in one table in the dashboard (`PRICING`). **Check them against anthropic.com/pricing before trusting the dollar figures.**
- Per-task token budget. The dashboard turns a robot amber at 80% and red at 100%.
- The lead's context stays small: workers return summaries, not file dumps.
- Prompt caching on the shared prefix (PRD and CONTRACT.md) for every worker.
- Usage limits matter more than dollars on a Claude plan. Run heavy stages on one module at a time (PRD §16).

## 7. Live dashboard (`dashboard/`)

- `index.html`: robots grid (one per agent, coloured by model and animated by state), lead task graph, token and cost meters per agent and in total, cost by model, live event log. Runs in **demo mode** with simulated S0 events, which are labelled as simulated.
- `server.js`: a zero-dependency Node server that serves the page and streams `events.jsonl` over Server-Sent Events (**live mode**).
- `hook.js`: the hook handler that turns Claude Code hook payloads into dashboard events and reads token usage from the transcript when it is there.

Event schema: `{ts, type: spawn|status|tokens|done|error|log, agent, role, model, task, in, out, cache_read}`.

## 8. Next steps (need your go-ahead)

1. Create `.claude/agents/*.md` for the 11 roles.
2. Add the hooks to `.claude/settings.json` so live mode shows real data.
3. Dry-run on S0 and compare the real token and cost numbers with the budgets.
