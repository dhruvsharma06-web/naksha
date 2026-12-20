# Compliance agent

Rule and Vastu findings for a plan, each with its source, clause and page, and a Strands agent that answers questions about them. No citation, no finding.

| File | What it does |
|---|---|
| `rules/dcpr_2034.json` | DCPR 2034 (Greater Mumbai) rules: clause, page, the exact words relied on, and each limit with the words that state it. |
| `rules/vastu_complete_guide.json` | Vastu placement rules from the Complete Vastu Guide, with section, paragraph, page and quote. |
| `rules.py` | Loads the rule files and refuses any rule without a source, clause, page or quote, or with a limit that is not in its quote. `cite()` is the only way to make a finding. |
| `checks.py` | `check(plan)` validates plan_json, measures it and returns contract findings `[{rule_source, clause, severity, message, element_ids}]`, blocking first. Pure code, no model. |
| `agent.py` | AgentCore entrypoint. Payload `{plan, question?}`. Without a question it returns the findings only. With one, the model reads them through the `get_findings` tool and explains them. |
| `tests/` | Hand-worked plans for every rule, both fixtures, rule-file checks, and agent tests with a fake model. |

```bash
uv run pytest agents/compliance
uv run python -c "import json; from agents.compliance.checks import check; print(json.dumps(check(json.load(open('fixtures/plan_2bhk.json'))), indent=1))"
COMPLIANCE_MODEL_ID=<bedrock model id> uv run python -m agents.compliance.agent   # needs AWS
```

The optional Vastu score (0 to 100) is not worked out here. It lives only in `web/lib/ui/vastu.ts`, so Python and the web cannot disagree on the number. The one thing both share is the rule for spotting a Vastu finding: its `rule_source` contains "vastu" in any case. `tests/test_vastu_source_names.py` pins that rule.

## What it checks

DCPR 2034, as published by MCGM (see `rag/SOURCES.md`). Sizes are clear sizes, inside the walls.

| Rule | Check | Severity |
|---|---|---|
| Reg. 37(2)(i), Table 14, Sr. 1 (p. 223) | Habitable room at least 2.4 m wide. Table 14 sets no minimum area for it. | blocking |
| Table 14, Sr. 2 and 3 (p. 223) | Kitchen at least 1.8 m wide (2.1 m when the home has one habitable room) | blocking |
| Table 14, Sr. 10 to 12 (p. 224) | Bathroom 1.50 m², 1.10 m; WC 1.10 m², 0.90 m; combined 2.20 m², 1.10 m. A `toilet` is taken to be combined. | blocking |
| Reg. 37(2)(iv)(c) (p. 226) | Kitchen window of at least 1 m² to open air | warning (an inner courtyard also counts) |
| Reg. 37(3)(ii)(a) (p. 226) | Bathroom or WC opening of 0.3 m² or 0.3 m wide to open air | warning (a shaft also counts) |
| Reg. 37(3)(ii)(b) (p. 226) | No bathroom or WC over a kitchen on the floor below | blocking |
| Reg. 37(14) (p. 229) | Doors at least 0.9 m wide (0.7 m to bathrooms, WCs and stores) and 2 m high. A puja room door needs 0.9 m. | blocking |
| Reg. 37(15)(i), Table 16, Sr. 1(b) (p. 230) | Stair room at least 0.90 m wide. This only catches a room too narrow for any stair: plan_json has no flight. | blocking |
| Reg. 40(1)(a) (p. 244) | Habitable room windows to open air at least one-sixth of its floor area | blocking |
| Reg. 40(1)(b) (p. 244) | Habitable room has an opening of at least 1 m²; a store has 0.3 m² with one side of 0.3 m | blocking; store warning |

Vastu, from the Complete Vastu Guide (traditional advice, never blocking):

| Rule | Warning when | Info when |
|---|---|---|
| Entrance (paras. 1 and 6, p. 6) | the main door (the widest door from outside) faces south | |
| Worship room (para. 1, p. 7) | it is in the south, or not on the ground floor | it is not in the northeast, north or east |
| Worship room (para. 4, p. 7) | a toilet is above or below it | |
| Kitchen (paras. 1 and 2, p. 7) | it is in the north, northeast or southwest, or shares a wall with a toilet | it is not in the southeast or northwest |
| Bedrooms (para. 1, p. 8) | a bedroom is in the northeast | a master bedroom is not in the southwest or northwest, or is downstairs in a house with an upper floor |
| Bathrooms (para. 1, p. 9) | it is in the northeast, east, southeast, southwest or centre | |
| Stairways (para. 1, p. 9) | they are in the northeast | they are not in the southwest, south or west |

## Method

- Clear room: the room polygon minus walls and columns, so rooms drawn to wall centre-lines and rooms drawn to inner wall faces both work.
- Width: the diameter of the largest circle that fits in the clear room. For a rectangle this is its shorter side. For an L-shaped room it is the width of its widest part, so a narrow arm can be missed but a wide room is never flagged.
- Windows: an opening lights a room when a point just past one face of its wall is in that room and a point past the other face is outside the house or in a balcony, verandah or terrace (Reg. 40(1)(c)). Windows into another room do not count. Rooms joined as open plan are checked one by one.
- Room kinds come from the words of the room `type`, so `attached_toilet` is a toilet and `family_lounge` is habitable. Habitable words: living, dining, bedroom, study, drawing, family, guest, hall, lounge.
- Directions: plan +y is north (docs/decisions.md). Vastu zones are Naksha's own reading of the guide's "northeast corner" or "west side": the house's bounding box over all floors, split 3 x 3, with a room in the zone that holds its centroid.

## Not checked yet

FSI, ground coverage, setbacks and open spaces (these need the plot and road width); room heights (plan_json has no heights); the 7.50 m light distance; inner courtyards and ventilation shafts; balcony widths, parking, fire, lifts, plinth; DCPR amendments after the MCGM copy (2020); Vastu advice on land, slopes, colours and furniture. The agent returns this list as `not_checked`.

## Needs from Dhruv

- `COMPLIANCE_MODEL_ID` in `.env.example` (name only; the value goes in Secrets Manager).
- AgentCore deploy of `agents/compliance/agent.py`, and `GET /projects/{id}/designs/{v}/findings` calling `checks.check`.
- Confirm that plan +y is north (docs/decisions.md), or add a north direction to plan_json or the plot.
