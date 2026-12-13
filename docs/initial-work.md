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
- [x] S0.1c CI fix for SHA-256 checkout (first run on PR #1 failed at checkout in every job), pushed to PR #1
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
- [ ] S0.4 Fixtures with Dhruv: plan_2bhk.json, plan_g1_villa.json, findings_sample.json, deviation_sample.json, boq_sample.json, quote_sample.json (Dhruv drafted findings/deviation/boq/care samples for S1.1: please review; quote_sample.json is still open, as the cost agent defines it)
- [ ] Check: eval set committed; web app loads; fixtures validate against the contract

## Both
- [ ] Read the hackathon rules: deadline, tracks, judging criteria, deliverables, AI-disclosure rule
- [ ] Start asking for a pilot construction site
- [ ] Agree the daily sync time and the weekly demo day

# Stage 1 (Walking skeleton)

## Dhruv
- [x] S1.1 (committed locally) API endpoints from the contract served from fixtures (`api/routes.py`, `api/store.py`), job pattern with `GET /jobs/{job_id}` (`api/jobs.py`) and WebSocket `/ws` (`api/ws.py`); fail-closed dev auth; every response checked against openapi.yaml in tests (`api/tests/test_routes.py`); fixtures checked against the contract (`contracts/tests/test_fixtures.py`). Open shapes raised as CR-15..CR-18.
- [x] S1.2 (committed locally) Orchestrator agent (`agents/orchestrator/orchestrator.py`, runtime `agents/orchestrator/app.py`) with tool `design_home` → Architect (`agents/architect/design.py`) returning validated fixture plans; the API brief job calls it when `ORCHESTRATOR_RUNTIME_ARN` / `ORCHESTRATOR_URL` is set; offline tests run the real Strands loop with a scripted model (`agents/common/testing.py`), plus an end-to-end test API → HTTP → orchestrator runtime
- [x] S1.2b-prep (committed locally) CDK stack `NakshaAgents` (`infra/lib/agents-stack.ts`) and `agents/orchestrator/Dockerfile`: AgentCore runtime from an arm64 image, role limited to image pull, logs and the two configured models; tests + synth offline, image NOT built (no Docker here)
- [ ] S1.2b Needs AWS + Docker: deploy with `-c orchestratorModelId=... -c architectModelId=...`, set the API's `ORCHESTRATOR_RUNTIME_ARN` from the stack output, run one real brief
- [x] S1.3a (committed locally) Cognito phone + SMS OTP user pool and web client as CDK stack `NakshaAuth` (tests + synth offline); API verifies Cognito ID tokens (`api/auth.py`, tests with locally signed tokens incl. algorithm-confusion and key-cache refetch limits); SMS-pumping guards: +91-only pre sign-up Lambda, WAF rate limits on the pool, SNS SMS spend cap
- [x] S1.4-prep (committed locally) CDK stack `NakshaApi` (`infra/lib/api-stack.ts`, only with `-c api=1`) and `api/Dockerfile`: CloudFront (HTTPS, WebSockets, WAF from `NakshaApiEdge` in us-east-1) -> VPC origin -> internal ALB (only CloudFront's origin security group, only with the secret origin header) -> one arm64 Fargate task; task role may only invoke the orchestrator runtime; tests + synth offline, image NOT built (no Docker here)
- [x] CI-images (committed locally) CI job `images` builds both arm64 images natively, checks the non-root user, pings the orchestrator and runs `infra/scripts/image_smoke.py` against the API image (deployed mode must refuse dev tokens; test mode runs one brief end to end); CI synth now covers all five stacks. The script passed against local uvicorn in both modes; the job itself first runs after a push
- [ ] S1.4b Needs AWS + Docker: deploy `NakshaApi`; check that `Authorization` and the WebSocket upgrade reach the API through CloudFront (`/health`, a signed-in `POST /projects`, `/ws`), that the ALB is not reachable from the internet and answers 403 without the origin header, and that the WAF rate rule blocks a burst
- [x] S1.5a (committed locally) Site photos to S3: stack `NakshaData` (`infra/lib/data-stack.ts`) with a private photos bucket (kept on delete, HTTPS/TLS 1.2+ only, CORS PUT from the web origins) and a function that deletes uploads over 10 MB (`infra/lambda/photo-guard`); the API answers `POST /photos` with a presigned S3 PUT when `NAKSHA_PHOTOS_BUCKET` is set (`api/photos.py`), the task role may only PutObject under `projects/`, and the stub upload is then off. Tests offline (fake keys, no AWS call)
- [ ] S1.5b Needs AWS: deploy `NakshaData` with the API; upload one photo from the browser through the presigned URL; check that an 11 MB upload is deleted, that the URL fails after 15 minutes, and that a PUT with an extra unsigned `x-amz-storage-class: DEEP_ARCHIVE` header is refused; add the bucket-size and failure-queue alarms
- [ ] S1.3b Needs AWS: deploy `NakshaAuth`, set `COGNITO_USER_POOL_ID` / `COGNITO_CLIENT_ID`, SMS sandbox exit + DLT registration for India, sign in once with a real phone

# Stage 2 (First real slice)

## Dhruv
- [x] S2.1a (committed locally) Text brief -> valid plan_json from a model: the Architect's model writes a room layout (`agents/architect/generate.py`), code compiles it to plan_json (`agents/architect/layout.py`), the validator checks it, one retry with the problems in the layout's own terms; tested offline with scripted models, including 300 random layouts that must all validate; the API accepts and labels model plans (CR-19)
- [ ] S2.1b Needs AWS + Bedrock access: run real briefs through a real model, record pass rate after one retry, latency and tokens per design
- [x] S2.2a (committed locally) F1.3 up to 5 follow-up questions per CR-20: fixed questions for missing plot size, floors, bedrooms, facing and parking (`agents/architect/facts.py`), asked once before any model call; answers added to the brief
- [ ] S2.2b Teammate: web screens for the questions (CR-20)
- [ ] S2.5 Teammate: 3D viewer in /web from `docs/3d-viewer.md` (plan_json in the browser, findings highlighted, ported parts of Home-Design only)
- [x] S2.4a (committed locally) F1.5 design edits per CR-21: the plan is turned back into a layout (`agents/architect/decompile.py`; exact round trip on compiled plans, both fixtures convert), the Architect's model gets the layout and the owner's request and writes the whole new layout, compiled, validated, one retry (`edit_layout`); the orchestrator runtime takes `{"edit": ...}` without calling its own model; the API edit job uses it and shares the brief caps. Tested offline with scripted models
- [ ] S2.4b Needs AWS + Bedrock: real edit requests, record how often the model keeps unrelated rooms unchanged
- [ ] S2.3 Design loop Architect <-> Compliance (needs the teammate's F3)

# Stage 3 (Site Watch)

## Dhruv
- [x] S3.1a (committed locally) Compare one measured element with the approved plan (`agents/site_watch/compare.py`): `expected` from the plan for exactly the measured quantities (openings: offset/width/sill/head; columns: position; walls: ends, either way round, and thickness), `offset_cm` = the largest difference, severity from the difference minus the measurement's uncertainty, `inconclusive` (ask for a closer photo) when the uncertainty straddles a threshold; output in the contract's Deviation shape. No model; tested offline
- [ ] S3.1b Dhruv to confirm the PROVISIONAL severity policy (docs/decisions.md) or replace it with cited tolerances
- [x] S3.0a (committed locally) Owner-approval gate (`agents/common/approvals.py`), the only path to a message for a contractor or vendor: `request_owner_approval` stores the exact text, recipient (+91 mobile) and purpose; only the owner approves or rejects, once; `send` takes only the approval id and sends the stored text at most once, within 24 h of approval; limits on pending, daily requests and sends per number; text cleaned and links refused; two agent tools bound to one owner, project and agent by the runtime. One process only until it moves to Aurora. Real sender (End User Messaging) and the owner's approve/reject endpoint not built yet
- [x] S3.0b (committed locally) WhatsApp sender for the gate (`agents/common/whatsapp.py`): one approved template with the owner's text as its only parameter, one attempt per send, recipient and text checked again before the call; approval text is now one paragraph of at most 700 characters. Not live until Dhruv creates the template and the sending number in AWS and grants the gate's role send rights on that number
- [x] S3.2a (committed locally) Site Watch agent (`agents/site_watch/watch.py`): reads a photo from S3 with the size checked first and a capped read, refuses anything but JPEG/PNG/WebP, gives a vision model the plan's elements and the rooms beside them (no sizes), and turns each `record_measurement` call into a comparison; only door/window width, sill and head and wall thickness are accepted, each with at least 1 cm uncertainty; one reading never stops work (held at fix_this_week until confirmed) and a reading under half or over twice the plan is inconclusive; at most 8 model calls and 40 tool calls per photo, 120 s read timeout; photos only from the project's own key, version-pinned, within Bedrock's 3.75 MB and 8000 px limits (read from the header). Tested offline with a scripted model; no real photo or model run yet
- [x] S3.2b-1 (committed locally) Photos are redrawn before the model sees them (`prepare_photo`, Pillow): 25 MP cap checked from the header before decoding and by Pillow, shrunk to 1568 px, upright, rebuilt from raw pixels as a fresh JPEG (no EXIF/GPS, comments, XMP or profiles), 2 decodes at once
- [ ] S3.2b A second-reading rule to confirm stop_work, and a per-account daily photo-check limit in the caller
- [ ] S3.2 Vision step: site photo -> measured elements with an uncertainty each (needs Bedrock and real site photos; the PRD gate is 80% or more correct with under 1 false alarm per 10 photos, measured on labelled photos)
- [ ] S3.3 Site Watch agent: photo upload -> vision -> compare -> stored deviations behind `GET /deviations` (replacing the sample fixture); needs CR-22 (photo check endpoint, drafted) accepted first
