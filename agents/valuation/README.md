# Valuation agent (Rent & Resale, PRD F8)

Monthly rent and resale value for a design, each as a range, and what design options are worth.
Every estimate is built only from comparable listings entered with the request: Naksha bundles no
rent or price dataset and never scrapes listing sites (PRD F8.1).

| File | What it does |
|---|---|
| `listings.py` | `parse_listings(raw)` checks each listing (kind, locality, carpet area, bedrooms, bathrooms, price, source) and returns the usable ones plus the rejected ones with a reason. |
| `features.py` | `design_features(plan)`: carpet area (clear room areas, no balconies), bedrooms, bathrooms and floors, measured from plan_json. |
| `model.py` | `estimate(listings, kind, locality, design)`: regression on log price with an 80% range (8+ listings), or price per m² (3 to 7), or the reason there is none. Names the listings, sources and localities used. |
| `options.py` | `design_options(...)`: value change from one more bedroom (rent and sale) and from letting the ground floor separately (rent), as ranges. |
| `agent.py` | AgentCore entrypoint. Payload `{plan, listings, locality?, question?}`. With a question the model reads the numbers through `get_valuation`. |
| `sample.py` | Writes `fixtures/valuation_sample.json` from the made-up `fixtures/listings_sample.json`. |

```bash
uv run pytest agents/valuation
uv run python -m agents.valuation.sample
VALUATION_MODEL_ID=<bedrock model id> uv run python -m agents.valuation.agent   # needs AWS
```

Limits: the range only reflects the listings given; a design far outside their sizes is flagged.
Listings need storing per project and an API route (docs/contract-change-requests.md, CR-23).
