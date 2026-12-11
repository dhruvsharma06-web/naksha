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
