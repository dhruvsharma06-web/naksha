# Decision log

Format: date · decision · why · who

- 2026-12-11 · Repo uses SHA-256 git object format · matches the GitHub repo · Dhruv
- 2026-12-11 · Multi-agent setup: Opus lead + Sonnet/Haiku subagents, quality rules in docs/agent-framework-plan.md §5b · speed without lowering quality · Dhruv
- 2026-12-11 · plan_json schema drafted from CONTRACT.md v1.0 (contracts/plan.schema.json) · contract first · Dhruv
- 2026-12-11 · Opening `offset` = distance from wall.from to the near edge of the opening, along the wall · Site Watch measures offsets in cm and needs one convention · Dhruv (to confirm with teammate)
- 2026-12-11 · Element ids are unique across the whole plan, not per floor · findings and deviations refer to element ids · Dhruv (to confirm)
- 2026-12-11 · Floor levels run 0, 1, 2... with no gaps; level 0 is the ground floor and the only one with entrances · simplest model that matches Indian G+n homes · Dhruv (to confirm)
- 2026-12-11 · Stair rooms are found by room type stairs/staircase/stair (case-insensitive) and overlap in plan between consecutive floors · plan_json has no stair element · Dhruv (to confirm)
- 2026-12-11 · Validator limits for untrusted plans: 10 floors; per floor 100 rooms, 500 walls, 500 openings, 500 columns; 200 points per room; numbers finite and within ±1000 · bounds geometry work (max-size plan validates in ~4 s) · Dhruv
- 2026-12-11 · openapi.yaml choices not in CONTRACT.md are listed in its info.description and in docs/contract-change-requests.md · contract first; nothing silent · Dhruv
- 2026-12-11 · CI checks out with `git init --object-format=sha256` + fetch of `github.sha` instead of actions/checkout · actions/checkout initialises a SHA-1 repo and cannot fetch from this SHA-256 repo (first CI run failed at checkout in every job) · Dhruv
- 2026-12-11 · Stage 1 API serves contract endpoints from an in-memory store and the sample fixtures; every response carries `X-Naksha-Data-Source: fixture` · lets the web app integrate now without passing sample data off as real · Dhruv
- 2026-12-11 · Until Cognito (S1.3) the API fails closed: 401 everywhere unless `NAKSHA_DEV_AUTH=1`, which accepts `Bearer dev-<user>` · no window where a deployed API is open · Dhruv
- 2026-12-11 · Endpoints with no backend yet answer honestly: quote jobs end in `not_implemented`, approve returns 404 (no negotiations exist), the WhatsApp webhook returns 501 without reading the event · never fake a success · Dhruv
- 2026-12-11 · Every stored design version passes `validate_plan` first; invalid plans are never written · plan_json is the source of truth · Dhruv
- 2026-12-11 · Dev auth is ignored when the process looks deployed (ECS/Lambda markers, or `NAKSHA_ENV` not local/test) · a stray `NAKSHA_DEV_AUTH=1` must never open a deployed API (security gate S1.1) · Dhruv
- 2026-12-11 · API limits: JSON bodies ≤ 64 KB checked before parsing; WebSocket ≤ 500 sockets, ≤ 10 per user, ≤ 100 subscriptions each, frames ≤ 4096 chars, text frames only; finished jobs are forgotten first when a user hits 1000 jobs · bounded memory on a small Fargate task · Dhruv
- 2026-12-11 · The orchestrator's `design_home` tool keeps the full plan in agent state and shows the model only a summary; the runtime returns the plan from state, never from model text, and the API validates it again before storing · the model cannot alter or invent a plan, and saves tokens · Dhruv
- 2026-12-11 · Agent tests run the real Strands loop with a scripted model (`agents/common/testing.py`) instead of mocking the agent · tests cover tool wiring, not just our own functions · Dhruv
- 2026-12-11 · CI pins third-party actions to commit SHAs, installs with `uv sync --locked`, and fails if gitleaks scanned zero commits · supply chain and a scanner that silently reads nothing · Dhruv
- 2026-12-11 · The API treats agent replies as untrusted: local agent URLs must be http on localhost (no userinfo, no redirects), replies ≤ 2 MB, plans ≤ 1 MB before validation, only `data_source: fixture` accepted until Stage 2 adds checked model output, agent error text is logged but users get our own wording, ≤ 3 running briefs per user · security gate S1.2 · Dhruv
