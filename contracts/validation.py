"""Validate data against the schemas in contracts/openapi.yaml and contracts/plan.schema.json.

Used by tests to check API responses and fixtures against the contract:

    validator = response_validator("/projects/{id}/boq", "get", 200)
    validator.validate(body)          # raises jsonschema.ValidationError on drift

OpenAPI 3.1 schemas are JSON Schema 2020-12, so plain jsonschema can check them. The
``./plan.schema.json`` reference in openapi.yaml resolves to the real plan schema.
"""

from __future__ import annotations

import json
from functools import cache
from pathlib import Path
from typing import Any
from urllib.parse import quote

import yaml
from jsonschema import Draft202012Validator
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

CONTRACTS = Path(__file__).resolve().parent
# Resource names only (".invalid" never resolves); the registry never fetches anything.
OPENAPI_URI = "https://contracts.naksha.invalid/openapi.yaml"
PLAN_URI = "https://contracts.naksha.invalid/plan.schema.json"


@cache
def openapi() -> dict[str, Any]:
    with (CONTRACTS / "openapi.yaml").open(encoding="utf-8") as f:
        return yaml.safe_load(f)


@cache
def _registry() -> Registry:
    with (CONTRACTS / "plan.schema.json").open(encoding="utf-8") as f:
        plan = json.load(f)
    return Registry().with_resources(
        [
            (OPENAPI_URI, Resource(contents=openapi(), specification=DRAFT202012)),
            (PLAN_URI, Resource(contents=plan, specification=DRAFT202012)),
        ]
    )


def _escape(token: str) -> str:
    return token.replace("~", "~0").replace("/", "~1")


def validator_at(pointer: str) -> Draft202012Validator:
    """A validator for the schema at a JSON pointer inside openapi.yaml."""
    ref = f"{OPENAPI_URI}#{quote(pointer, safe='/~')}"
    return Draft202012Validator(
        {"$ref": ref},
        registry=_registry(),
        format_checker=Draft202012Validator.FORMAT_CHECKER,
    )


def component_validator(name: str) -> Draft202012Validator:
    """A validator for ``components/schemas/<name>``."""
    if name not in openapi()["components"]["schemas"]:
        raise KeyError(f"no schema {name!r} in openapi.yaml")
    return validator_at(f"/components/schemas/{_escape(name)}")


def response_validator(path: str, method: str, status: int) -> Draft202012Validator:
    """A validator for the JSON body of one documented response.

    ``status`` falls back to the operation's ``default`` response, as OpenAPI does. Raises
    KeyError when the operation does not exist or the response has no JSON body.
    """
    spec = openapi()
    op = spec["paths"][path][method]
    key = str(status) if str(status) in op["responses"] else "default"
    if key not in op["responses"]:
        raise KeyError(f"{method.upper()} {path} documents no {status} response")
    response = op["responses"][key]
    pointer = f"/paths/{_escape(path)}/{method}/responses/{key}"
    if "$ref" in response:
        pointer = response["$ref"].removeprefix("#")
        response = _resolve(spec, pointer)
    if "application/json" not in response.get("content", {}):
        raise KeyError(f"{method.upper()} {path} {key} has no JSON body")
    return validator_at(f"{pointer}/content/application~1json/schema")


def _resolve(doc: dict[str, Any], pointer: str) -> Any:
    node: Any = doc
    for token in pointer.lstrip("/").split("/"):
        node = node[token.replace("~1", "/").replace("~0", "~")]
    return node
