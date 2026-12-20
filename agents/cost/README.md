# Cost agent (Cost Negotiator)

Bill of quantities (BOQ) from a plan, quote checking against market benchmarks, a counter-offer draft, and a Strands agent that answers questions about them.

| File | What it does |
|---|---|
| `boq.py` | `takeoff(plan)` validates plan_json, measures it and returns contract BOQ lines `[{item, unit, quantity, stage}]`. Pure code, no model. |
| `rates.py`, `rates/` | Rate benchmarks per BOQ item from MCGM's 2018 schedule of rates, each cited by item code and page. Range = schedule rate ± 15% (Naksha's band). |
| `quotes.py` | `check_quote(quote, boq)` matches each quote line to a BOQ item, converts units (sq ft, cft, brass), and flags rates above the range with the gap in rupees and percent. Also checks quantities against the BOQ (15%) and amount = rate × quantity. `lines_from_textract` reads quote tables from a Textract response. |
| `negotiation.py` | `draft_counter_offer(check)` drafts a message for the flagged lines, proposing the median rate with its citation. It only drafts: status `awaiting_approval`. |
| `agent.py` | AgentCore entrypoint. Payload `{plan, question?, quote?, city?}`. Without a question it returns the BOQ, and with a quote the check and the draft. With a question, the model reads them through the `get_boq` and `get_quote_check` tools. |
| `tests/` | Hand-worked quantities for a one-room plan, a two-room plan and `fixtures/plan_2bhk.json`, plus agent tests with a fake model. |

```bash
uv run pytest agents/cost
uv run python -c "import json; from agents.cost.boq import takeoff; print(json.dumps(takeoff(json.load(open('fixtures/plan_2bhk.json'))), indent=1))"
COST_MODEL_ID=<bedrock model id> uv run python -m agents.cost.agent   # needs AWS
```

## What it measures

| Stage | Items | Unit |
|---|---|---|
| structure | RCC columns, RCC slab, RCC lintels | m3 |
| masonry | Brick masonry, one line per wall thickness | m3 |
| doors_windows | Doors and windows, grouped by size (width x height) | nos |
| plastering | External, internal and ceiling plaster | m2 |
| flooring | Toilets and wet areas, other rooms (stair rooms left out) | m2 |
| painting | Exterior, interior walls, interior ceilings | m2 |

The method:
- Walls are rectangles around their centre-line. Ends that meet another wall are stretched to that wall's far face, and the masonry is the union of the rectangles. Thicker walls own shared junctions.
- Columns are cut out of the masonry and measured as RCC.
- Openings and lintels are deducted from the wall that holds them.
- Wall faces are the outline of walls plus columns. The part on the building's outer edge is external.
- Floor areas are the rooms minus the walls.

## Assumptions

All assumptions are in `ASSUMPTIONS` in `boq.py`, each with a note:
- storey height 3.0 m;
- slab 0.15 m, which gives a clear wall height of 2.85 m;
- lintels 0.15 m deep, with 0.15 m bearing on each side.

plan_json has no heights yet. If it gets them, they replace these values.

## Not measured yet

See `NOT_MEASURED` in `boq.py`: foundations, plinth, beams, stair flights, parapets, roofing, plumbing, electrical and fittings.

Plaster deducts every opening in full on each face and adds no reveals. IS 1200 has size-based deduction rules that are not applied yet.

## Quote checking: what to know

- Benchmarks are 2018 MCGM rates, not escalated. A 2026 quote will often look high against them. Before real quotes are judged, the rates need a cited cost index or a newer schedule (`ESCALATION` in `rates.py`).
- Only Mumbai has rates. Other cities return `no_benchmark` for every line.
- Doors and windows have no rate yet (the schedule measures them per m², the BOQ per piece).
- A line is never guessed: brickwork without a thickness, or plaster without internal or external, is `no_match` with the reason.
- Uploaded quotes (PDF or photo) are read with Textract (`textract.py`): images with `analyze_document`, PDFs with an async job (up to 50 pages, 120 s). Tables become quote lines through the same parser as typed lines; a table that continues on the next page without its header keeps the previous header when it has as many columns. Send `{"quote": {"document": {"bucket", "key"}}}`; the reply adds `quote_document: {pages, partial, lines_read}`.
- `fixtures/quote_sample.json` is a made-up quote; `fixtures/quote_check_sample.json` is the real output of the check on it. Regenerate with `uv run python -m agents.cost.sample`.

## Needs from Dhruv

- `COST_MODEL_ID` added to `.env.example` (name only).
- An AgentCore deploy for this agent.
- The API route `GET /projects/{id}/boq` calling `takeoff`.
- Quotes: the upload (CR-15), IAM for Textract (`AnalyzeDocument`, `StartDocumentAnalysis`, `GetDocumentAnalysis`) and S3 read on the upload bucket, the quote job calling this agent, and the job result shape (CR-21).
- Approval: `request_owner_approval` and the send over End User Messaging after `POST /negotiations/{id}/approve` (with CR-1).
- The rates table in Aurora (PRD entity RateBenchmark), seeded from `rates/`.
