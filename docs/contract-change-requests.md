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
| CR-12 | Deviation `expected` / `observed` | shape not defined yet (Site Watch needs it: proposed `{x, y, z}` in metres plus `wall_id`). Note: `fixtures/deviation_sample.json` uses a per-element shape instead (`{at_m: [x, y]}` for a column, `{wall, offset_m}` for a door, `{sill_m}` for a window). Pick one before Site Watch writes deviations; the sample file follows whichever is chosen |
| CR-13 | Care plan item shapes | StagePlan and CareTask from the PRD data model |
| CR-14 | Room `type` vocabulary | free text today; propose a fixed list (living, kitchen, bedroom, toilet, puja, stairs, ...) |
| CR-20 | Job `result` for `POST /brief` and `POST /designs/{v}/edit` | "shape depends on the job type"; the web needs the new version number to open it. Propose `{v}` (integer ≥ 1) for both. The web's "Ask for a change" box reads `{v}`, `{version}` or a bare number until this is agreed (Atharva, 2026-12-16) |
| CR-21 | Quote line, quote check result and negotiation shapes | `POST /projects/{id}/quotes` returns a job, but the quote, the job result and the draft are not defined. Propose: quote line `{line_no, description, unit, quantity, rate_inr, amount_inr?}`; job result `{check: {quote_id, vendor, city, lines[], totals, notes[]}, negotiation: {quote_id, status: awaiting_approval, lines[], saving_inr, draft_message} \| null}`; each checked line adds `boq_item`, `boq_stage` (the matched BOQ item's stage, or null when the line has no BOQ item or the item is not in this BOQ), `status` (above_range, within_range, below_range, no_match, no_benchmark, not_in_boq, unit_mismatch, bad_line), `benchmark {unit, low_inr, median_inr, high_inr, month, source}`, `gap_inr`, `gap_pct`, `quantity_check`, `arithmetic_ok`. As built in `agents/cost/quotes.py`; sample in `fixtures/quote_check_sample.json`. The approve call also needs the negotiation id and the text approved (CR-1) (Atharva, 2026-12-16). Update 2026-12-19: the web client sends `{upload_id}` (CR-15, purpose `quote`) in place of `s3_key` (`submitQuote` in `web/lib/api/client.ts`). The quotes page also needs a way to show the latest check after a reload: propose `GET /projects/{id}/quotes/latest` returning the same `{check, negotiation}` or 404. The cost agent can now read an uploaded PDF or photo quote with Textract (`agents/cost/textract.py`) |
| CR-22 | 3D model upload for Site Watch (F2.4) | The web downloads the 3D model as a `.glb` in the browser only. To send it to Site Watch: add `purpose: design_model`, `content_type: model/gltf-binary`, max 50 000 000 bytes to CR-15 uploads; the server then sets the design's `glb_url`. (Atharva, 2026-12-16). Update 2026-12-19: built on the web behind the live API (`saveDesignModel` in `web/lib/api/client.ts`, "Send to Site Watch" on the design page, hidden in sample mode). It needs one more endpoint to set `glb_url`: `POST /projects/{id}/designs/{v}/model {upload_id}` returning `{glb_url}`; 404 if the upload is not a `design_model` of this project, 422 if the file is not a valid `.glb` |
| CR-23 | Rent and resale estimate (F8) | No endpoint exists. Propose `POST /projects/{id}/valuation` with `{listings: [{id?, kind: rent\|sale, locality, carpet_area_m2, bedrooms, bathrooms, price_inr, source, floor?, age_years?}] (max 500), locality?, question?}` for a design version, returning a job whose result is `{design: {carpet_area_m2, bedrooms, bathrooms, floors}, locality, rent, sale, options[], rejected_listings[], notes[]}`; `rent`/`sale` are `{kind, available: true, method: regression\|price_per_m2, interval, middle_inr, low_inr, high_inr, r2, basis: {listings, listing_ids, sources, localities, area_range_m2}, notes}` or `{kind, available: false, reason}`; each option is `{option, label, kind, available, method?, change?, assumption?, middle_inr?, low_inr?, high_inr?, reason?}`. Listings are entered by the owner (PRD F8.1: data the team has the right to use); they need storing per project. As built in `agents/valuation/agent.py`; sample in `fixtures/valuation_sample.json` (Atharva, 2026-12-16). Update 2026-12-19: the web client has `startValuation` and a checked reader for the job result (`valuationFromJob`). The page also needs `GET /projects/{id}/valuation/latest` (same result, or 404) to show the last estimate after a reload |
| CR-24 | Renovation (F9) | No endpoint exists. Propose `POST /projects/{id}/renovation` with `{sketch: {rooms: [{name, type, width_m, depth_m, row}] (1 to 30), entrance?} \| plan: plan_json, changes?: [{room, kind, length_m?}] (max 50), photos?: [{room, upload_id}] (max 10, CR-15 purpose `room_photo`), question?}`, returning a job whose result is `{plan, valid, validation: {errors[], warnings[]}, room_names?, warnings[], notes[], pricing?: {lines[], not_priced[], totals: {low_inr, median_inr, high_inr}, notes[]}, photo_notes?: [{room, key, notes: [{element, condition, note, source: model_reading}]}], photo_error?, answer?, answer_error?}`. A valid draft plan could then be saved as a design version (CR-19). Proposed changes from the Architect agent can fill `changes` later. As built in `agents/renovation/agent.py`; sample in `fixtures/renovation_sample.json` (Atharva, 2026-12-19) |

## New features (head start for the joint sessions, drafted 2026-12-13)

Drafted by Atharva for the joint sessions; nothing here is agreed. All new endpoints use the existing
error shape `{error: {code, message, retryable}}` and the existing job pattern (`202 {job_id}`, result on
`GET /jobs/{job_id}`). Errors common to every endpoint below, not repeated per row:

| Status | `code` | `retryable` | When |
|---|---|---|---|
| 401 | `unauthorized` | false | No or bad token |
| 404 | `not_found` | false | Project, upload or job does not exist, or belongs to another user (CR-6) |
| 422 | `validation_error` | false | Body fails the schema |
| 429 | `rate_limited` | true | Per-user limit on model-backed calls (CR-8); `Retry-After` header set |
| 502 | `agent_unavailable` | true | Model or agent runtime did not answer |

### CR-15 Uploads (generalises CR-2 and CR-3)

One presigned-upload call for every file the client sends (room photos, plan images, quotes, site photos).
The client never sends an S3 key; later calls pass the `upload_id`.

`POST /projects/{id}/uploads`

```json
{"purpose": "room_photo", "content_type": "image/jpeg", "size_bytes": 2400000}
```

- `purpose`: `room_photo` | `plan_image` | `quote` | `site_photo` | `model_render` (a still of our own 3D view, for the exterior render)
- `content_type` by purpose: images `image/jpeg`, `image/png`, `image/webp`; `plan_image` and `quote` also `application/pdf`
- `size_bytes`: 1 to 15 000 000 (images), 1 to 20 000 000 (PDF)

`201`

```json
{"upload_id": "upl_01HX...", "url": "https://...", "fields": {"key": "...", "policy": "..."},
 "expires_in": 900, "max_bytes": 2400000}
```

- `url` + `fields` are an S3 presigned POST with `content-length-range` 1..`size_bytes` and the exact content type.
- Key is chosen by the server under `projects/{id}/uploads/{upload_id}`.

Errors: `415 unsupported_media_type` (type not allowed for the purpose), `413 too_large` (size over the limit).
When another call names the upload: `404 not_found`, `409 upload_not_ready` (file not yet in S3, retryable),
`410 upload_expired` (unused for 24 h), `422 wrong_purpose` (for example a quote passed to Studio).

### CR-16 AI Design Studio

Four job endpoints. Each returns `202 {job_id}`; the job result shapes are below. Generated images are
stored by the server and returned as presigned GET URLs (expire in 1 h; `GET /jobs/{job_id}` re-signs).

| Endpoint | Request | Job result |
|---|---|---|
| `POST /projects/{id}/studio/restyle` | `{upload_id, room_id?, style, notes?}` | `{images: [StudioImage]}` |
| `POST /projects/{id}/studio/recolour` | `{upload_id, room_id?, colour: {hex, name?}, surface: "walls"}` | `{images: [StudioImage]}` |
| `POST /projects/{id}/studio/palette` | `{upload_id?, room_id?, v?, preferences?}` | `{palette: [PaletteColour], notes}` |
| `POST /projects/{id}/studio/exterior` | `{v, upload_id, style, notes?}` | `{images: [StudioImage]}` |

- `style`: `modern` | `minimal` | `traditional_indian` | `contemporary_indian` | `industrial` | `scandinavian`
- `notes`, `preferences`: free text, `maxLength` 500 (CR-4)
- `colour.hex`: `^#[0-9A-Fa-f]{6}$`
- `room_id`, `v`: optional links to plan_json, so the palette can use the room's direction and type
- exterior: `upload_id` has purpose `model_render` (the browser captures the 3D view of version `v`), so the render keeps the real shape of the house
- `palette` needs at least one of `upload_id` or `room_id`

```json
StudioImage   {"url": "https://...", "width": 1024, "height": 1024, "seed": 42, "label": "SAMPLE"}
PaletteColour {"hex": "#E8DCC4", "name": "Warm sand", "use": "walls",
               "reason": "Light, warm tone that matches the wooden floor in the photo",
               "citation": null}
Citation      {"rule_source": "...", "clause": "...", "page": 0}
```

- `use`: `walls` | `accent` | `ceiling` | `trim`
- `citation` (same fields as a Finding, plus `page`) is required for any reason that rests on Vastu or a
  rule (no citation, no finding). A purely visual reason sets `citation: null`.
- Open: the Vastu guide in `rag/` has no colour guidance (checked 2026-12-13), so colour-by-direction
  advice needs a second licensed source first. Until then every palette reason is visual.
- `label` is `"SAMPLE"` in sample mode and `"GENERATED"` otherwise, so the client can never show a
  generated image as a photo of the real room

Job errors (in `JobStatus.error`): `image_unreadable` (not a room photo, or too dark/small; not retryable),
`content_filtered` (image model refused the input or output; not retryable), `model_unavailable`
(image model not enabled in the account or region; retryable after setup).

### CR-17 Plan import (image or PDF to plan_json)

`POST /projects/{id}/plan-import`

```json
{"upload_id": "upl_01HX...", "scale": {"known_length_m": 3.0, "note": "bedroom 1 width"}, "floors": 1}
```

- `upload_id`: purpose `plan_image`
- `scale`: optional; without it the model reads written dimensions from the drawing
- `floors`: 1 to 4, how many floors the drawing shows

`202 {job_id}`; job result:

```json
{"plan": {"...": "plan_json, valid against plan.schema.json"},
 "warnings": [{"code": "dimension_guessed", "element_ids": ["f0_r_kitchen"], "message": "..."}],
 "confidence": 0.72}
```

- The server validates `plan` with `validate_plan` before returning it; an invalid plan is never returned.
- `warnings[].code`: `dimension_guessed` | `room_type_guessed` | `opening_unplaced` | `scale_missing` | `walls_not_closed`
- The result is a draft only: it is saved as a design version only through CR-19, after the owner checks it in the editor.

Job errors: `image_unreadable`, `not_a_plan` (no walls found), `plan_invalid` (could not produce a
schema-valid plan; message lists the first schema errors), all not retryable.

### CR-18 `/agents/studio` folder owner

New agent folder for CR-16 and CR-17 (`agents/studio`: vision prompts, palette tool, image-model client,
plan-import tool). Proposed owner: **Teammate**, branch prefix `feat/mate-`, since it pairs with `/web`
and the compliance citations. Dhruv reviews; the Bedrock runtime wiring and IAM stay in `/infra`.
Needs a CLAUDE.md folder-ownership row (Dhruv edits).

### CR-19 Save an edited design as a new version

The editor (A1) changes plan_json locally; today it can only export a file.

`POST /projects/{id}/designs`

```json
{"plan_json": {"...": "full plan_json"}, "base_version": 3, "source": "editor", "note": "moved kitchen door"}
```

- `base_version`: the version the edit started from; integer ≥ 1 (CR-11)
- `source`: `editor` | `plan_import`
- `note`: optional, `maxLength` 200

`201`

```json
{"v": 4, "findings_job_id": "job_01HX..."}
```

- The server validates `plan_json` with `validate_plan`; then queues the compliance check for the new version.
- Versions are never overwritten.

Errors: `409 version_conflict` (`base_version` is not the latest; message names the latest; not retryable,
the client reloads and merges), `422 plan_invalid` (schema errors listed, at most 20).
