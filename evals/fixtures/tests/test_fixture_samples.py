"""Every fixtures/*_sample.json is marked as sample data. Response samples are keyed by the web
app's sample projects, valid against the response schema of their endpoint in
contracts/openapi.yaml, and refer only to elements that exist in the sample plans. The quote
samples have no schema in the contract yet (CR-21) and get their own checks."""

import json
import math
import re
from pathlib import Path

import pytest
import yaml
from jsonschema import Draft202012Validator

from agents.compliance import sample as findings_sample
from agents.cost import sample as boq_sample

ROOT = Path(__file__).resolve().parents[3]
FIXTURES = ROOT / "fixtures"
OPENAPI = yaml.safe_load((ROOT / "contracts" / "openapi.yaml").read_text(encoding="utf-8"))
# Sample file -> the GET endpoint whose 200 response it stands in for.
ENDPOINTS = {
    "findings_sample.json": "/projects/{id}/designs/{v}/findings",
    "boq_sample.json": "/projects/{id}/boq",
    "deviation_sample.json": "/projects/{id}/deviations",
    "care_sample.json": "/projects/{id}/care",
}
# Samples with no response schema in the contract yet: file -> what it stands in for.
NO_SCHEMA_YET = {
    "quote_sample.json": "a contractor's quote, the input to POST /projects/{id}/quotes",
    "quote_check_sample.json": "the result of the quote check job (shape proposed in CR-21)",
    "listings_sample.json": "made-up comparable listings, the input to the valuation (CR-23)",
    "valuation_sample.json": "the valuation result (shape proposed in CR-23)",
    "renovation_sample.json": "the renovation result (shape proposed in CR-24)",
}
SAMPLES = sorted(p.name for p in FIXTURES.glob("*_sample.json"))
RESPONSE_SAMPLES = [name for name in SAMPLES if name not in NO_SCHEMA_YET]


def load(name: str):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def web_sample_projects() -> dict[str, str]:
    """Sample project id -> plan file, read from SAMPLE_PROJECTS in the web client."""
    client = (ROOT / "web" / "lib" / "api" / "client.ts").read_text(encoding="utf-8")
    return dict(re.findall(r'"(sample-[\w-]+)":\s*\{[^}]*plan:\s*"([^"]+)"', client))


PROJECTS = web_sample_projects()


def response_validator(path: str) -> Draft202012Validator:
    op = OPENAPI["paths"][path]["get"]
    schema = op["responses"]["200"]["content"]["application/json"]["schema"]
    return Draft202012Validator({**schema, "components": OPENAPI["components"]})


def plan_elements(plan_file: str) -> dict[str, dict]:
    plan = load(plan_file)
    out: dict[str, dict] = {}
    for floor in plan["floors"]:
        for kind in ("rooms", "walls", "openings", "columns"):
            for element in floor.get(kind, []):
                out[element["id"]] = element
    return out


def test_sample_projects_agree_between_python_and_web():
    assert PROJECTS == {"sample-2bhk": "plan_2bhk.json", "sample-villa": "plan_g1_villa.json"}
    assert findings_sample.SAMPLE_PROJECTS == PROJECTS
    assert boq_sample.SAMPLE_PROJECTS == PROJECTS


def test_every_sample_file_has_an_endpoint():
    assert SAMPLES
    assert set(SAMPLES) <= set(ENDPOINTS) | set(NO_SCHEMA_YET), "add the new sample to ENDPOINTS"


@pytest.mark.parametrize("name", SAMPLES)
def test_sample_is_marked(name):
    assert load(name)["_note"].startswith("SAMPLE DATA")


@pytest.mark.parametrize("name", RESPONSE_SAMPLES)
def test_sample_is_marked_and_keyed_by_project(name):
    data = load(name)
    assert data["_note"].startswith("SAMPLE DATA")
    assert set(data) - {"_note"} == set(PROJECTS)


@pytest.mark.parametrize("name", RESPONSE_SAMPLES)
def test_sample_matches_the_endpoint_schema(name):
    validator = response_validator(ENDPOINTS[name])
    for project_id in PROJECTS:
        errors = [e.message for e in validator.iter_errors(load(name)[project_id])]
        assert not errors, f"{name} {project_id}: {errors[:3]}"


def test_schema_check_catches_bad_rows():
    finding = {"rule_source": "s", "clause": "c", "severity": "fatal", "message": "m"}
    errors = list(response_validator(ENDPOINTS["findings_sample.json"]).iter_errors([finding]))
    assert len(errors) == 2  # severity not in the enum; element_ids missing
    deviation = {"photo_id": "", "element_id": "w", "expected": 1, "observed": 2}
    deviation |= {"offset_cm": 3, "severity": "note", "status": "open"}
    errors = list(response_validator(ENDPOINTS["deviation_sample.json"]).iter_errors([deviation]))
    assert [e.validator for e in errors] == ["minLength"]  # photo_id is an Id: non-empty


@pytest.mark.parametrize("name", RESPONSE_SAMPLES)
def test_sample_refers_only_to_plan_elements(name):
    for project_id, plan_file in PROJECTS.items():
        known = plan_elements(plan_file)
        response = load(name)[project_id]
        rows = response["care_tasks"] if isinstance(response, dict) else response
        for row in rows:
            ids = row.get("element_ids", [row["element_id"]] if "element_id" in row else [])
            assert set(ids) <= set(known), f"{name} {project_id}: unknown {set(ids) - set(known)}"


def _expected_from_plan(element: dict, expected: dict) -> dict:
    """The plan's own values for the keys a deviation's expected block uses."""
    values = {"at_m": element.get("at"), "wall": element.get("wall")}
    values |= {"offset_m": element.get("offset"), "sill_m": element.get("sill")}
    return {key: values[key] for key in expected}


def _distance_cm(expected: dict, observed: dict) -> float:
    if "at_m" in expected:
        return 100 * math.dist(expected["at_m"], observed["at_m"])
    key = "offset_m" if "offset_m" in expected else "sill_m"
    return 100 * abs(observed[key] - expected[key])


@pytest.mark.skipif("deviation_sample.json" not in SAMPLES, reason="no deviation sample")
def test_deviations_start_from_the_plan_and_their_offsets_add_up():
    data = load("deviation_sample.json")
    for project_id, plan_file in PROJECTS.items():
        known = plan_elements(plan_file)
        for d in data[project_id]:
            element = known[d["element_id"]]
            expected = d["expected"]
            assert _expected_from_plan(element, expected) == expected, d["element_id"]
            assert d["offset_cm"] == pytest.approx(_distance_cm(d["expected"], d["observed"])), d[
                "element_id"
            ]


def test_quote_samples_belong_to_a_sample_project():
    quote = load("quote_sample.json")
    assert quote["project_id"] in PROJECTS
    check = load("quote_check_sample.json")
    assert set(check) - {"_note"} == {quote["project_id"]}
    result = check[quote["project_id"]]
    assert result["check"]["quote_id"] == quote["quote_id"]
    assert len(result["check"]["lines"]) == len(quote["lines"])
    assert result["negotiation"]["status"] == "awaiting_approval"
