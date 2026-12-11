# CONTRACT.md v1.0 (Integration lead: Dhruv)

Only the Integration lead edits this file. Teammates send a CONTRACT CHANGE REQUEST.

## plan_json (contracts/plan.schema.json)
units: "m"; floors[]: {level, rooms[], walls[], openings[], columns[]}
room:    {id, type, polygon[[x,y]]}
wall:    {id, from[x,y], to[x,y], thickness}
opening: {id, wall, type: door|window, offset, width, sill, head}
column:  {id, at[x,y], size[w,d]}

## Job pattern
Long calls return 202 {job_id}; result arrives on WebSocket topic job/{job_id}
and GET /jobs/{job_id} -> {status: queued|running|done|error, result?, error?}

## Error shape (all endpoints)
{error: {code, message, retryable: bool}}

## Endpoints
POST /projects                              -> {project_id}
POST /projects/{id}/brief                   {text?, audio_s3_key?} -> 202 job
GET  /projects/{id}/designs/{v}             -> {plan_json, glb_url, findings[]}
POST /projects/{id}/designs/{v}/edit        {text} -> 202 job (new version)
GET  /projects/{id}/designs/{v}/findings    -> [{rule_source, clause, severity, message, element_ids[]}]
POST /projects/{id}/plot                    {polygon_geojson, facing, road_sides[]}
GET  /projects/{id}/care                    -> {stages[], care_tasks[]}
POST /projects/{id}/photos                  -> {upload_url, photo_id}
GET  /projects/{id}/deviations              -> [{photo_id, element_id, expected, observed, offset_cm, severity, status}]
GET  /projects/{id}/boq                     -> [{item, unit, quantity, stage}]
POST /projects/{id}/quotes                  {s3_key} -> 202 job
POST /negotiations/{id}/approve             -> {sent: bool}
POST /webhooks/whatsapp                     (End User Messaging events)

## Fixtures (fixtures/)
plan_2bhk.json, plan_g1_villa.json, findings_sample.json,
deviation_sample.json, boq_sample.json, quote_sample.json

## Severity values
finding: blocking|warning|info     deviation: stop_work|fix_this_week|note
