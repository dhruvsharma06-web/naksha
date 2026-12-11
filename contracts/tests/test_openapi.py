"""contracts/openapi.yaml must be valid OpenAPI 3.1 and match CONTRACT.md v1.0 exactly."""

from __future__ import annotations

import copy
import re
from dataclasses import dataclass
from pathlib import Path

import pytest
import yaml
from openapi_spec_validator import validate

ROOT = Path(__file__).resolve().parents[2]
OPENAPI_PATH = ROOT / "contracts" / "openapi.yaml"
CONTRACT_PATH = ROOT / "CONTRACT.md"
METHODS = {"get", "post", "put", "patch", "delete"}


@pytest.fixture(scope="module")
def spec() -> dict:
    return yaml.safe_load(OPENAPI_PATH.read_text(encoding="utf-8"))


ENDPOINT_RE = re.compile(r"^(GET|POST|PUT|PATCH|DELETE)\s+(/\S+)(.*)$")
EXTERNAL_REF = "./plan.schema.json"


@dataclass
class ContractEndpoint:
    method: str
    path: str
    request_fields: list[tuple[str, bool]] | None  # (name, required)
    job: bool = False
    response_fields: list[str] | None = None
    response_is_array: bool = False


def parse_fields(body: str) -> list[tuple[str, bool]]:
    """'text? , audio_s3_key?' -> [('text', False), ('audio_s3_key', False)]."""
    fields = []
    for token in body.split(","):
        token = token.split(":")[0].strip()
        if not token:
            continue
        optional = token.endswith("?")
        token = token.rstrip("?").replace("[]", "").strip()
        fields.append((token, not optional))
    return fields


def parse_contract_endpoints() -> list[ContractEndpoint]:
    text = CONTRACT_PATH.read_text(encoding="utf-8")
    section = text.split("## Endpoints", 1)[1].split("\n## ", 1)[0]
    endpoints = []
    for line in section.splitlines():
        m = ENDPOINT_RE.match(line.strip())
        if not m:
            continue
        method, path, rest = m.group(1).lower(), m.group(2), m.group(3)
        req_part, _, resp_part = rest.partition("->")
        req = re.search(r"\{([^}]*)\}", req_part)
        ep = ContractEndpoint(method, path, parse_fields(req.group(1)) if req else None)
        resp_part = resp_part.strip()
        if re.match(r"^202\s+job\b", resp_part):
            ep.job = True
        else:
            resp = re.search(r"\{([^}]*)\}", resp_part)
            if resp:
                ep.response_fields = [n for n, _ in parse_fields(resp.group(1))]
                ep.response_is_array = resp_part.startswith("[")
        endpoints.append(ep)
    return endpoints


def contract_endpoints() -> set[tuple[str, str]]:
    text = CONTRACT_PATH.read_text(encoding="utf-8")
    found = {(e.method, e.path) for e in parse_contract_endpoints()}
    # The job pattern section defines GET /jobs/{job_id} inline.
    if "GET /jobs/{job_id}" in text:
        found.add(("get", "/jobs/{job_id}"))
    return found


def resolve(spec: dict, node):
    """Follow internal #/... $refs. External refs are returned unchanged."""
    while isinstance(node, dict) and "$ref" in node and node["$ref"].startswith("#/"):
        target = spec
        for part in node["$ref"][2:].split("/"):
            target = target[part]
        node = target
    return node


def check_endpoint(spec: dict, ep: ContractEndpoint) -> list[str]:
    """Return a list of mismatches between one contract endpoint and the spec."""
    op = spec["paths"].get(ep.path, {}).get(ep.method)
    if op is None:
        return [f"{ep.method.upper()} {ep.path}: missing in openapi.yaml"]
    problems = []
    label = f"{ep.method.upper()} {ep.path}"

    if ep.request_fields is not None:
        body = op.get("requestBody", {}).get("content", {}).get("application/json", {})
        schema = resolve(spec, body.get("schema", {}))
        names = {n for n, _ in ep.request_fields}
        props = set(schema.get("properties", {}))
        if props != names:
            problems.append(f"{label}: request fields {sorted(names)} != spec {sorted(props)}")
        required = set(schema.get("required", []))
        needed = {n for n, req in ep.request_fields if req}
        if not needed <= required:
            problems.append(f"{label}: non-optional {sorted(needed - required)} not required")
        if required - needed:
            problems.append(f"{label}: optional {sorted(required - needed)} marked required")
        if not needed:
            branches = [set(b.get("required", [])) for b in schema.get("anyOf", [])]
            if {frozenset(b) for b in branches} != {frozenset({n}) for n in names}:
                problems.append(f"{label}: all-optional fields need anyOf one-of-each")

    responses = op["responses"]
    if ep.job:
        if responses.get("202") != {"$ref": "#/components/responses/JobAccepted"}:
            problems.append(f"{label}: 202 must be the JobAccepted response")
        accepted = resolve(spec, spec["components"]["responses"]["JobAccepted"])
        schema = accepted["content"]["application/json"]["schema"]
        if set(schema.get("properties", {})) != {"job_id"} or schema.get("required") != ["job_id"]:
            problems.append(f"{label}: JobAccepted must have exactly required job_id")
    elif ep.response_fields is not None:
        code = next((c for c in ("200", "201", "204") if c in responses), None)
        if code is None:
            return [*problems, f"{label}: no 200/201/204 response"]
        resp = resolve(spec, responses[code])
        schema = resolve(spec, resp.get("content", {}).get("application/json", {}).get("schema"))
        if ep.response_is_array:
            if not isinstance(schema, dict) or schema.get("type") != "array":
                return [*problems, f"{label}: response must be an array"]
            schema = resolve(spec, schema["items"])
        if not isinstance(schema, dict):
            return [*problems, f"{label}: response has no schema"]
        if set(schema.get("properties", {})) != set(ep.response_fields):
            problems.append(
                f"{label}: response fields {sorted(ep.response_fields)} "
                f"!= spec {sorted(schema.get('properties', {}))}"
            )
        if set(schema.get("required", [])) != set(ep.response_fields):
            problems.append(f"{label}: response required != {sorted(ep.response_fields)}")
    return problems


def spec_endpoints(spec: dict) -> set[tuple[str, str]]:
    return {
        (method, path)
        for path, item in spec["paths"].items()
        for method in item
        if method in METHODS
    }


def test_openapi_is_valid(spec):
    validate(spec, base_uri=OPENAPI_PATH.as_uri())


def test_contract_has_endpoints():
    endpoints = parse_contract_endpoints()
    assert endpoints, "no endpoints parsed from CONTRACT.md"
    assert len({(e.method, e.path) for e in endpoints}) == len(endpoints)
    # Endpoints section plus GET /jobs/{job_id} from the job pattern section.
    assert len(contract_endpoints()) == len(endpoints) + 1


def test_parser_handles_contract_line_shapes():
    by_key = {(e.method, e.path): e for e in parse_contract_endpoints()}
    brief = by_key[("post", "/projects/{id}/brief")]
    assert brief.request_fields == [("text", False), ("audio_s3_key", False)] and brief.job
    findings = by_key[("get", "/projects/{id}/designs/{v}/findings")]
    assert findings.response_is_array
    assert findings.response_fields == [
        "rule_source",
        "clause",
        "severity",
        "message",
        "element_ids",
    ]
    assert by_key[("post", "/negotiations/{id}/approve")].response_fields == ["sent"]
    assert by_key[("post", "/projects/{id}/plot")].request_fields == [
        ("polygon_geojson", True),
        ("facing", True),
        ("road_sides", True),
    ]
    webhook = by_key[("post", "/webhooks/whatsapp")]
    assert webhook.request_fields is None and webhook.response_fields is None


def test_every_endpoint_matches_contract_fields(spec):
    problems = [p for ep in parse_contract_endpoints() for p in check_endpoint(spec, ep)]
    assert not problems, "\n".join(problems)


def test_field_comparison_detects_drift(spec):
    by_key = {(e.method, e.path): e for e in parse_contract_endpoints()}
    deviations = by_key[("get", "/projects/{id}/deviations")]
    assert check_endpoint(spec, deviations) == []

    broken = copy.deepcopy(spec)
    dev = broken["components"]["schemas"]["Deviation"]
    dev["properties"]["offset"] = dev["properties"].pop("offset_cm")
    dev["required"] = ["offset" if r == "offset_cm" else r for r in dev["required"]]
    assert any("offset_cm" in p for p in check_endpoint(broken, deviations))

    broken = copy.deepcopy(spec)
    edit = broken["paths"]["/projects/{id}/designs/{v}/edit"]["post"]
    edit["requestBody"]["content"]["application/json"]["schema"]["required"] = []
    assert check_endpoint(broken, by_key[("post", "/projects/{id}/designs/{v}/edit")])

    broken = copy.deepcopy(spec)
    schema = broken["paths"]["/projects/{id}/brief"]["post"]["requestBody"]["content"]
    del schema["application/json"]["schema"]["anyOf"]
    assert check_endpoint(broken, by_key[("post", "/projects/{id}/brief")])


def test_every_contract_endpoint_is_in_openapi(spec):
    missing = contract_endpoints() - spec_endpoints(spec)
    assert not missing, f"in CONTRACT.md but not openapi.yaml: {sorted(missing)}"


def test_no_endpoint_outside_the_contract(spec):
    extra = spec_endpoints(spec) - contract_endpoints()
    assert not extra, f"in openapi.yaml but not CONTRACT.md: {sorted(extra)}"


def test_every_operation_returns_the_error_shape(spec):
    for path, item in spec["paths"].items():
        for method, op in item.items():
            if method in METHODS:
                assert op["responses"].get("default") == {"$ref": "#/components/responses/Error"}, (
                    f"{method.upper()} {path} lacks the shared error response"
                )


def test_async_endpoints_return_202(spec):
    async_ops = [(e.method, e.path) for e in parse_contract_endpoints() if e.job]
    assert async_ops, "no 202 job endpoints parsed from CONTRACT.md"
    for method, path in async_ops:
        responses = spec["paths"][path][method]["responses"]
        assert responses.get("202") == {"$ref": "#/components/responses/JobAccepted"}


def test_severity_values_match_contract(spec):
    schemas = spec["components"]["schemas"]
    assert schemas["Finding"]["properties"]["severity"]["enum"] == ["blocking", "warning", "info"]
    assert schemas["Deviation"]["properties"]["severity"]["enum"] == [
        "stop_work",
        "fix_this_week",
        "note",
    ]
    assert schemas["JobStatus"]["properties"]["status"]["enum"] == [
        "queued",
        "running",
        "done",
        "error",
    ]


def test_findings_require_a_citation(spec):
    finding = spec["components"]["schemas"]["Finding"]
    assert {"rule_source", "clause"} <= set(finding["required"])
    assert finding["properties"]["rule_source"]["minLength"] == 1
    assert finding["properties"]["clause"]["minLength"] == 1


def test_only_the_webhook_skips_auth(spec):
    assert spec["security"] == [{"cognito": []}]
    unauthenticated = [
        (method, path)
        for path, item in spec["paths"].items()
        for method, op in item.items()
        if method in METHODS and op.get("security") == []
    ]
    assert unauthenticated == [("post", "/webhooks/whatsapp")]
