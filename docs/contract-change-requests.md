# Contract change requests (open)

Raised during the S0.3 review. Each needs a decision from Dhruv (Integration lead) and the teammate before CONTRACT.md v1.1. Nothing here is applied yet.

## Security (from the security review; recommended before any API code is written)

| # | Change | Why | Proposed |
|---|---|---|---|
| CR-1 | Approval cannot send twice | A double tap or retry on `POST /negotiations/{id}/approve` could message the contractor twice; the approval is not tied to the exact text approved | Require an `Idempotency-Key` header; body carries the draft version or hash being approved; 409 if already sent; response `{status: sent\|already_sent, approval_id}` instead of `{sent: bool}` |
| CR-2 | No raw S3 keys from the client | `{s3_key}` on quotes (and `audio_s3_key` on brief) lets a user point at another project's file | Client sends an `upload_id` returned by a presigned-upload call; server maps it to a key under `projects/{id}/` |
| CR-3 | Photo upload limits | `POST /photos` has no body, so content type and size cannot be enforced | Body `{content_type, size_bytes, room_id?}`; presigned POST with a content-length-range; URL expiry 15 min stated |
| CR-4 | Input size limits | Unbounded strings and arrays | `maxLength` on `text` (4000), keys and ids; `maxItems` on `road_sides`; `facing` as an enum (N, NE, E, SE, S, SW, W, NW); GeoJSON polygon ≤ 64 points |
| CR-5 | plan.schema.json caps | Mirror the validator limits in the schema so every consumer rejects huge plans early | `maxItems` and number `minimum`/`maximum` as in docs/decisions.md |
| CR-6 | Ownership of resources without a project in the path | `/negotiations/{id}/approve`, `/jobs/{job_id}` and the WebSocket topic need an ownership lookup | Ids are random (UUID/ULID); other users' resources return 404; WebSocket subscriptions are authorised; consider `/projects/{id}/negotiations/{nid}/approve` |
| CR-7 | Webhook hardening | Inbound WhatsApp events | Document 401/403, replay protection (event id + time window), body size limit |
| CR-8 | Error and rate-limit responses | LLM-backed job endpoints cost money per call | Document 401/403/404/429; error messages never include stack traces or other users' data |

## Shapes not defined in CONTRACT.md v1.0 (currently chosen in openapi.yaml)

| # | Item | Current choice |
|---|---|---|
| CR-9 | `POST /projects` request body | none; PRD entity suggests `{city, budget_inr}` |
| CR-10 | Status codes | 200 on `POST /projects` and approve; 204 on `POST /plot` |
| CR-11 | Design version `v` | integer ≥ 1 |
| CR-12 | Deviation `expected` / `observed` | Proposed (replaces the earlier `{x, y, z}` idea): both are objects with the same keys, one per measured quantity, in metres in the plan's own terms. Door/window: `offset_m`, `width_m`, `sill_m`, `head_m` (numbers). Column: `at_m` [x, y]. Wall: `from_m`, `to_m` ([x, y]), `thickness_m`. Only the measured quantities appear. `offset_cm` is the largest difference (a point's distance for positions), rounded to 0.1 cm. Matches `fixtures/deviation_sample.json` and `agents/site_watch/compare.py`. |
| CR-13 | Care plan item shapes | StagePlan and CareTask from the PRD data model |
| CR-14 | Room `type` vocabulary | free text today; propose a fixed list (living, kitchen, bedroom, toilet, puja, stairs, ...) |

## Raised while building S1.1 (the API served from fixtures)

| # | Item | What the API does now (open for confirmation) |
|---|---|---|
| CR-15 | WebSocket protocol for topic `job/{job_id}` | One socket at `/ws`. First frame `{"action":"auth","token":"<bearer>"}` within 10 s (the token stays out of URLs and access logs), answered `{"ack":"auth"}`; a bad auth frame closes with code 4401. The socket also closes with 4401 when the token expires (at most 1 h after auth); the client reconnects with a fresh token. Then `{"action":"subscribe"\|"unsubscribe","topic":"job/<id>"}`. Server sends `{"topic","data":JobStatus}` on subscribe and on every change, and `{"error":{...},"topic"?}` for a refused frame. In AWS this maps to an API Gateway WebSocket API. |
| CR-16 | Job `result` shapes | Brief and edit jobs: `{project_id, v, data_source}`, where `v` is the new design version. Quote job: not defined yet (the cost agent owns it); today it ends in `status: error`, code `not_implemented`. |
| CR-17 | `X-Naksha-Data-Source` response header | Additive. Every contract response says where its data came from: `fixture` in Stage 1. The web app should show a "sample data" badge while it says `fixture`. |
| CR-19 | `data_source` values and mixed responses (refines CR-16, CR-17) | `data_source` (job results) is `fixture` (sample plan) or `model` (laid out by the Architect's model from the brief). An edit job's result keeps its base version's source until edits are real. The `X-Naksha-Data-Source` header lists every source behind a response, sorted and comma-separated: `GET /projects/{id}/designs/{v}` of a model design with sample findings says `fixture, model`; `GET /jobs/{job_id}` of a finished design says that design's source. The web app shows the "sample data" badge whenever the header contains `fixture`. |
| CR-20 | Follow-up questions for a brief (F1.3, S2.2) | A finished brief job may return `{project_id, questions: [{id, text}]}` with no `v` when facts are missing. At most 5 questions, worded from a fixed list (plot size, floors, bedrooms, facing, parking), so no model text reaches the owner. The owner answers with `POST /projects/{id}/brief {text, answers: {question_id: answer}}`; the server combines the original brief with the answers and designs as usual. Questions are asked once per brief: after answers the design goes ahead. `answers` keys must be question ids (≤ 5), values 1..200 chars; `text` with `answers` replaces the waiting brief; `answers` with no `text` and no waiting brief is 409 `no_pending_brief`; the waiting brief is settled when the request arrives, so a second answer post gets 409 and a new brief replaces a waiting one. Audio-only briefs are not checked for missing facts yet (no transcript) and clear any waiting brief. Web app side: teammate. |
| CR-21 | Design edit results and errors (F1.5) | With the design agent configured, `POST /projects/{id}/designs/{v}/edit` makes a real edit: the new version's plan is laid out by the Architect's model and labelled `data_source: "model"`; without it the new version is still an unchanged copy labelled like the base. A failed edit job ends in `error` with one of: `edit_unavailable` (no edit model, not retryable), `not_editable` (the design has shapes the editor cannot express, e.g. non-rectangular rooms; not retryable), `bad_base` (not retryable), `design_failed` (retryable), `agent_unavailable`, `bad_agent_reply`, `invalid_plan`. An edited version is rebuilt from rooms, doors, windows and open edges: room ids use the `f<level>_<name>` form, and door and window positions, sill and head heights, wall thickness, wall and opening ids and columns follow the Architect's standard rules, so they can differ from the base version even where the owner asked for no change (the web app should say so). Web app side: teammate. |
| CR-18 | Fixture list | Adds `fixtures/care_sample.json` (for `GET /care`) to the files named in CONTRACT.md. All sample citations start with `FIXTURE:` so they cannot be taken for real rules. |

Server-side already, without a contract change:
- CR-4 limits: `text` ≤ 4000 chars, keys ≤ 1024, `facing` ≤ 32 chars, `road_sides` ≤ 8 items, polygon rings ≤ 64 positions and ≤ 10 rings, and valid GeoJSON (closed rings, lon/lat in range, no self-intersection). `facing` is not an enum yet, because the contract still allows any string.
- CR-6: ids are random (128 bits); another user's project, job, negotiation or WebSocket topic answers 404 / `not_found`.
- CR-2 (partly): `audio_s3_key` and `s3_key` must be `projects/{project_id}/...` for the caller's own project, with no empty, `.` or `..` segments; otherwise 422. Upload ids are still the proposed end state.
- Also stricter than the contract: design version `v` ≤ 1,000,000; each `road_sides` item ≤ 32 chars; GeoJSON positions are 2–3 JSON numbers (numeric strings refused) and rings have ≥ 4 positions; request bodies ≤ 64 KB (413 `too_large`), photo uploads ≤ 10 MB.
- Care tasks, deviations and BOQ only list items whose elements exist in the project's latest design, and are empty before the first design.
- `POST /projects/{id}/brief` and `POST /projects/{id}/designs/{v}/edit` answer 429 `limit_reached` when the caller has 3 designs (briefs and edits together) running, and 503 `busy` (retryable) when 10 are running across all users (CR-19 cost guards).
