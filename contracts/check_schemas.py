"""Contract checks run in CI.

1. Every JSON Schema in contracts/ is a valid Draft 2020-12 schema.
2. Every fixtures/plan_*.json validates against contracts/plan.schema.json.
3. Every other JSON file in fixtures/ parses.

Exit code 0 when all pass, 1 otherwise.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parent.parent
CONTRACTS = ROOT / "contracts"
FIXTURES = ROOT / "fixtures"


def load(path: Path) -> object:
    with path.open(encoding="utf-8") as f:
        return json.load(f)


def main() -> int:
    errors: list[str] = []

    schemas = sorted(CONTRACTS.glob("*.schema.json"))
    if not schemas:
        errors.append("no *.schema.json found in contracts/")
    for schema_path in schemas:
        try:
            Draft202012Validator.check_schema(load(schema_path))
            print(f"ok      schema  {schema_path.relative_to(ROOT)}")
        except Exception as exc:  # noqa: BLE001 - report every failure
            errors.append(f"{schema_path.relative_to(ROOT)}: invalid schema: {exc}")

    plan_schema_path = CONTRACTS / "plan.schema.json"
    validator = Draft202012Validator(load(plan_schema_path)) if plan_schema_path.exists() else None

    fixture_files = sorted(FIXTURES.glob("*.json")) if FIXTURES.exists() else []
    for fx in fixture_files:
        rel = fx.relative_to(ROOT)
        try:
            data = load(fx)
        except json.JSONDecodeError as exc:
            errors.append(f"{rel}: not valid JSON: {exc}")
            continue
        if fx.name.startswith("plan_") and validator is not None:
            problems = sorted(validator.iter_errors(data), key=lambda e: list(e.path))
            if problems:
                for p in problems:
                    where = "/".join(str(x) for x in p.path) or "<root>"
                    errors.append(f"{rel}: {where}: {p.message}")
                continue
            print(f"ok      plan    {rel}")
        else:
            print(f"ok      json    {rel}")

    if not fixture_files:
        print("note    no fixtures yet (fixtures/*.json); only schemas were checked")

    for e in errors:
        print(f"FAIL    {e}")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
