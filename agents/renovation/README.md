# Renovation agent (F9)

Shared folder. Turns an owner's hand-measured sketch of an existing home into a draft plan_json,
prices the changes the owner wants, and reads room photos for condition notes.

| File | What it does |
|---|---|
| `sketch.py` | Room list (width x depth, row) -> draft plan on a grid, walls, doors, windows; checked with `agents.common.plan_validator` |
| `pricing.py` | Change list -> quantities from the plan and rates from `agents/cost/rates` (cited); changes with no cited rate are listed, not priced |
| `photos.py` | Photo in S3 -> condition notes from a vision model (Bedrock Converse), labelled `model_reading` |
| `agent.py` | `handle(payload, agent_factory, read_photo)` and the AgentCore entrypoint |
| `sample.py` | Writes `fixtures/renovation_sample.json` (SAMPLE DATA) |

Run the tests: `uv run pytest agents/renovation`

Regenerate the sample: `uv run python -m agents.renovation.sample`

Run locally (AWS credentials with Bedrock and S3 access):

    RENOVATION_MODEL_ID=<bedrock model id> AWS_REGION=ap-south-1 uv run python -m agents.renovation.agent

The endpoint is proposed in `docs/contract-change-requests.md` (CR-24). Not built here: the API
endpoint, photo storage, the Architect agent's proposed changes and Time & Care timing.
