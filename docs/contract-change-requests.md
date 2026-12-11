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
| CR-12 | Deviation `expected` / `observed` | shape not defined yet (Site Watch needs it: proposed `{x, y, z}` in metres plus `wall_id`) |
| CR-13 | Care plan item shapes | StagePlan and CareTask from the PRD data model |
| CR-14 | Room `type` vocabulary | free text today; propose a fixed list (living, kitchen, bedroom, toilet, puja, stairs, ...) |

## Raised while building S1.1 (the API served from fixtures)

| # | Item | What the API does now (open for confirmation) |
|---|---|---|
| CR-15 | WebSocket protocol for topic `job/{job_id}` | One socket at `/ws`. First frame `{"action":"auth","token":"<bearer>"}` within 10 s (the token stays out of URLs and access logs), answered `{"ack":"auth"}`; a bad auth frame closes with code 4401. The socket also closes with 4401 when the token expires (at most 1 h after auth); the client reconnects with a fresh token. Then `{"action":"subscribe"\|"unsubscribe","topic":"job/<id>"}`. Server sends `{"topic","data":JobStatus}` on subscribe and on every change, and `{"error":{...},"topic"?}` for a refused frame. In AWS this maps to an API Gateway WebSocket API. |
| CR-16 | Job `result` shapes | Brief and edit jobs: `{project_id, v, data_source}`, where `v` is the new design version. Quote job: not defined yet (the cost agent owns it); today it ends in `status: error`, code `not_implemented`. |
| CR-17 | `X-Naksha-Data-Source` response header | Additive. Every contract response says where its data came from: `fixture` in Stage 1. The web app should show a "sample data" badge while it says `fixture`. |
| CR-18 | Fixture list | Adds `fixtures/care_sample.json` (for `GET /care`) to the files named in CONTRACT.md. All sample citations start with `FIXTURE:` so they cannot be taken for real rules. |

Server-side already, without a contract change:
- CR-4 limits: `text` ≤ 4000 chars, keys ≤ 1024, `facing` ≤ 32 chars, `road_sides` ≤ 8 items, polygon rings ≤ 64 positions and ≤ 10 rings, and valid GeoJSON (closed rings, lon/lat in range, no self-intersection). `facing` is not an enum yet, because the contract still allows any string.
- CR-6: ids are random (128 bits); another user's project, job, negotiation or WebSocket topic answers 404 / `not_found`.
- CR-2 (partly): `audio_s3_key` and `s3_key` must be `projects/{project_id}/...` for the caller's own project, with no empty, `.` or `..` segments; otherwise 422. Upload ids are still the proposed end state.
- Also stricter than the contract: design version `v` ≤ 1,000,000; each `road_sides` item ≤ 32 chars; GeoJSON positions are 2–3 JSON numbers (numeric strings refused) and rings have ≥ 4 positions; request bodies ≤ 64 KB (413 `too_large`), photo uploads ≤ 10 MB.
- Care tasks, deviations and BOQ only list items whose elements exist in the project's latest design, and are empty before the first design.
