"""Contract endpoints (api/routes.py), the job pattern and the job WebSocket (api/ws.py).

Every JSON response is checked against contracts/openapi.yaml with contracts.validation.
"""

from __future__ import annotations

import asyncio
import copy
import json
import math
import socket
import threading
import time
from urllib.parse import parse_qs, urlsplit

import pytest
import uvicorn
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from agents.architect import facts
from agents.common.testing import ScriptedModel
from agents.orchestrator import app as orchestrator_app
from agents.orchestrator.orchestrator import build_orchestrator
from api import main, routes
from api import photos as photos_module
from api import store as store_module
from api.agent_client import AgentCallError, AgentCoreClient, LocalAgentClient
from api.errors import ApiError
from api.jobs import JobHub, run_job
from api.routes import MAX_PHOTO_BYTES
from api.store import Job, Negotiation, Store
from api.ws import MAX_CONNECTIONS_PER_USER, MAX_SUBSCRIPTIONS, Connections
from contracts.validation import response_validator

A = {"Authorization": "Bearer dev-alice"}
B = {"Authorization": "Bearer dev-bob"}

SQUARE = {
    "type": "Polygon",
    "coordinates": [[[77.0, 12.0], [77.001, 12.0], [77.001, 12.001], [77.0, 12.001], [77.0, 12.0]]],
}
PLOT = {"polygon_geojson": SQUARE, "facing": "east", "road_sides": ["east"]}


@pytest.fixture(autouse=True)
def _questions_step(request, monkeypatch):
    """Older tests send short briefs and expect a design; the question step (CR-20) is off for
    them. Tests marked ``questions`` run it for real."""
    if request.node.get_closest_marker("questions") is None:
        monkeypatch.setattr(routes, "questions_for", lambda brief: [])


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("NAKSHA_DEV_AUTH", "1")
    monkeypatch.setenv("NAKSHA_ENV", "test")
    monkeypatch.setenv("NAKSHA_STUB_JOB_DELAY_S", "0")
    monkeypatch.delenv("ORCHESTRATOR_RUNTIME_ARN", raising=False)
    monkeypatch.delenv("ORCHESTRATOR_URL", raising=False)
    monkeypatch.delenv("NAKSHA_PHOTOS_BUCKET", raising=False)
    monkeypatch.delenv("COGNITO_USER_POOL_ID", raising=False)
    monkeypatch.delenv("COGNITO_CLIENT_ID", raising=False)
    main.app.state.store = Store()
    main.app.state.hub = JobHub()
    main.app.state.ws_connections = Connections()
    with TestClient(main.app) as c:
        yield c


def checked(resp, path: str, method: str, status: int, source: str = "fixture"):
    """Assert the status, that the JSON body matches the contract, and the data-source label."""
    assert resp.status_code == status, resp.text
    if status != 204:
        response_validator(path, method, status).validate(resp.json())
    assert resp.headers["X-Naksha-Data-Source"] == source
    return resp.json() if status != 204 else None


def new_project(client, headers=A) -> str:
    return checked(client.post("/projects", headers=headers), "/projects", "post", 200)[
        "project_id"
    ]


def finished_job(client, job_id: str, headers=A, source: str = "fixture") -> dict:
    resp = client.get(f"/jobs/{job_id}", headers=headers)
    return checked(resp, "/jobs/{job_id}", "get", 200, source)


def designed_project(client, text="2BHK on a 30x40 plot", headers=A) -> str:
    pid = new_project(client, headers)
    resp = client.post(f"/projects/{pid}/brief", json={"text": text}, headers=headers)
    job_id = checked(resp, "/projects/{id}/brief", "post", 202)["job_id"]
    assert finished_job(client, job_id, headers)["status"] == "done"
    return pid


def load_fixture(name: str):
    with (store_module.FIXTURES / name).open(encoding="utf-8") as f:
        return json.load(f)


# Auth ---------------------------------------------------------------------------------

PROTECTED = [
    ("post", "/projects", None),
    ("post", "/projects/p/brief", {"text": "x"}),
    ("get", "/projects/p/designs/1", None),
    ("post", "/projects/p/designs/1/edit", {"text": "x"}),
    ("get", "/projects/p/designs/1/findings", None),
    ("post", "/projects/p/plot", PLOT),
    ("get", "/projects/p/care", None),
    ("post", "/projects/p/photos", None),
    ("get", "/projects/p/deviations", None),
    ("get", "/projects/p/boq", None),
    ("post", "/projects/p/quotes", {"s3_key": "k"}),
    ("post", "/negotiations/n/approve", None),
    ("get", "/jobs/j", None),
]


@pytest.mark.parametrize(("method", "path", "body"), PROTECTED)
@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Authorization": "Bearer nope"},
        {"Authorization": "Basic dev-alice"},
        {"Authorization": "Bearer dev-"},
        {"Authorization": "Bearer dev-Alice"},
        {"Authorization": "Bearer dev-" + "a" * 41},
    ],
)
def test_contract_endpoints_need_a_valid_token(client, method, path, body, headers):
    resp = client.request(method, path, json=body, headers=headers)
    assert resp.status_code == 401
    assert resp.json()["error"]["code"] == "unauthorized"


def test_everything_is_401_when_dev_auth_is_off(client, monkeypatch):
    monkeypatch.delenv("NAKSHA_DEV_AUTH")
    resp = client.post("/projects", headers=A)
    assert resp.status_code == 401
    assert resp.json()["error"]["message"] == "missing or invalid bearer token"


def test_auth_is_checked_before_the_body(client):
    resp = client.post("/projects/p/brief", json={"wrong": 1})
    assert resp.status_code == 401


# Data source and errors -----------------------------------------------------------------


def test_contract_responses_say_they_are_fixtures_even_errors(client):
    assert client.post("/projects", headers=A).headers["X-Naksha-Data-Source"] == "fixture"
    assert client.get("/projects/x/boq", headers=A).headers["X-Naksha-Data-Source"] == "fixture"
    assert "X-Naksha-Data-Source" not in client.get("/health").headers


def test_generated_docs_are_not_served(client):
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path).status_code == 404


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("get", "/projects/{pid}/designs/1"),
        ("get", "/projects/{pid}/designs/1/findings"),
        ("get", "/projects/{pid}/care"),
        ("get", "/projects/{pid}/deviations"),
        ("get", "/projects/{pid}/boq"),
        ("post", "/projects/{pid}/photos"),
    ],
)
def test_other_users_projects_look_missing(client, method, path):
    pid = designed_project(client, headers=A)
    resp = client.request(method, path.format(pid=pid), headers=B)
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "not_found"
    assert client.request(method, path.format(pid=pid), headers=A).status_code == 200


def test_other_users_cannot_write_to_a_project(client):
    pid = new_project(client, A)
    assert client.post(f"/projects/{pid}/brief", json={"text": "x"}, headers=B).status_code == 404
    assert client.post(f"/projects/{pid}/plot", json=PLOT, headers=B).status_code == 404
    assert client.post(f"/projects/{pid}/quotes", json={"s3_key": "k"}, headers=B).status_code == (
        404
    )


def test_ids_are_unguessable(client):
    ids = {new_project(client) for _ in range(20)}
    assert len(ids) == 20
    assert all(i.startswith("prj_") and len(i) == 4 + 32 for i in ids)


# Projects, briefs and designs ---------------------------------------------------------


def test_brief_creates_a_validated_2bhk_design(client):
    pid = designed_project(client, "2BHK please")
    body = checked(
        client.get(f"/projects/{pid}/designs/1", headers=A),
        "/projects/{id}/designs/{v}",
        "get",
        200,
    )
    assert body["plan_json"] == load_fixture("plan_2bhk.json")
    assert body["glb_url"] is None
    assert body["findings"]
    assert all(f["rule_source"].startswith("FIXTURE") for f in body["findings"])


@pytest.mark.parametrize("text", ["G+1 house", "a g + 1 home", "Villa", "duplex", "two-storey"])
def test_two_floor_briefs_get_the_villa(client, text):
    pid = designed_project(client, text)
    plan = client.get(f"/projects/{pid}/designs/1", headers=A).json()["plan_json"]
    assert plan == load_fixture("plan_g1_villa.json")


def test_brief_job_result_names_the_new_version(client):
    pid = new_project(client)
    job_id = client.post(f"/projects/{pid}/brief", json={"text": "x"}, headers=A).json()["job_id"]
    job = finished_job(client, job_id)
    assert job == {
        "status": "done",
        "result": {"project_id": pid, "v": 1, "data_source": "fixture"},
    }


def test_audio_only_brief_is_accepted(client):
    pid = new_project(client)
    key = f"projects/{pid}/audio/brief.m4a"
    resp = client.post(f"/projects/{pid}/brief", json={"audio_s3_key": key}, headers=A)
    checked(resp, "/projects/{id}/brief", "post", 202)


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"text": ""},
        {"text": None},
        {"audio_s3_key": None, "text": "x"},
        {"text": "x", "extra": 1},
        {"text": "x" * 4001},
        {"text": 5},
        [],
    ],
)
def test_bad_briefs_are_rejected(client, body):
    pid = new_project(client)
    resp = client.post(f"/projects/{pid}/brief", json=body, headers=A)
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "validation_error"


def test_edit_creates_a_new_version(client):
    pid = designed_project(client)
    resp = client.post(
        f"/projects/{pid}/designs/1/edit", json={"text": "bigger kitchen"}, headers=A
    )
    job = finished_job(
        client, checked(resp, "/projects/{id}/designs/{v}/edit", "post", 202)["job_id"]
    )
    assert job["result"]["v"] == 2
    v1 = client.get(f"/projects/{pid}/designs/1", headers=A).json()
    v2 = client.get(f"/projects/{pid}/designs/2", headers=A).json()
    assert v1 == v2  # no design agent configured: the edit is an unchanged copy


def test_edit_of_a_missing_version_is_404_and_starts_no_job(client):
    pid = designed_project(client)
    resp = client.post(f"/projects/{pid}/designs/9/edit", json={"text": "x"}, headers=A)
    assert resp.status_code == 404
    assert len(main.app.state.store.jobs) == 1  # only the brief


@pytest.mark.parametrize("v", ["0", "-1", "abc", "1.5", "1000001"])
def test_bad_design_versions_are_rejected(client, v):
    pid = designed_project(client)
    assert client.get(f"/projects/{pid}/designs/{v}", headers=A).status_code == 422


def test_missing_design_version_is_404(client):
    pid = new_project(client)
    resp = client.get(f"/projects/{pid}/designs/1", headers=A)
    assert resp.status_code == 404
    response_validator("/projects/{id}/designs/{v}", "get", 404).validate(resp.json())


def test_findings_only_name_elements_of_the_plan(client):
    for text, prefix in (("2bhk", "f0_"), ("G+1", "g")):
        pid = designed_project(client, text)
        resp = client.get(f"/projects/{pid}/designs/1/findings", headers=A)
        findings = checked(resp, "/projects/{id}/designs/{v}/findings", "get", 200)
        assert findings
        assert all(i.startswith(prefix) for f in findings for i in f["element_ids"])


# Plot ---------------------------------------------------------------------------------


def test_plot_is_saved(client):
    pid = new_project(client)
    checked(client.post(f"/projects/{pid}/plot", json=PLOT, headers=A), "", "post", 204)
    assert main.app.state.store.projects[pid].plot["facing"] == "east"


def _plot(coords=None, **over):
    body = copy.deepcopy(PLOT)
    if coords is not None:
        body["polygon_geojson"]["coordinates"] = coords
    body.update(over)
    return body


@pytest.mark.parametrize(
    "body",
    [
        _plot([[[77, 12], [77.001, 12], [77.001, 12.001], [77, 12.001]]]),  # not closed
        _plot([[[77, 12], [77.001, 12.001], [77.001, 12], [77, 12.001], [77, 12]]]),  # bow tie
        _plot([[[200, 12], [200.1, 12], [200.1, 12.1], [200, 12]]]),  # longitude out of range
        _plot([[[77, 12], [77, 12], [77, 12], [77, 12]]]),  # no area
        _plot([[[77, 12], [78, 12], [77, 12]]]),  # too few positions
        _plot([]),
        _plot([[[77], [78, 12], [78, 13], [77]]]),
        _plot(facing=""),
        _plot(facing="x" * 33),
        _plot(road_sides=["e"] * 9),
        _plot(extra=True),
        {**PLOT, "polygon_geojson": {"type": "Point", "coordinates": [77, 12]}},
    ],
)
def test_bad_plots_are_rejected(client, body):
    pid = new_project(client)
    resp = client.post(f"/projects/{pid}/plot", json=body, headers=A)
    assert resp.status_code == 422, resp.text


def test_nan_coordinates_are_rejected(client):
    pid = new_project(client)
    raw = json.dumps(PLOT).replace("77.001", "NaN", 1)
    assert "NaN" in raw
    resp = client.post(
        f"/projects/{pid}/plot",
        content=raw,
        headers={**A, "Content-Type": "application/json"},
    )
    assert resp.status_code == 422


# Site and cost fixtures ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("path", "fixture"),
    [
        ("/projects/{id}/care", "care_sample.json"),
        ("/projects/{id}/deviations", "api/deviation_sample.json"),
        ("/projects/{id}/boq", "api/boq_sample.json"),
    ],
)
def test_fixture_endpoints_match_the_contract(client, path, fixture):
    pid = designed_project(client)  # every sample element exists in the 2BHK
    body = checked(client.get(path.replace("{id}", pid), headers=A), path, "get", 200)
    assert body == load_fixture(fixture)


# Photos -------------------------------------------------------------------------------


def _upload(client):
    pid = new_project(client)
    body = checked(
        client.post(f"/projects/{pid}/photos", headers=A), "/projects/{id}/photos", "post", 200
    )
    return body


def test_photo_upload_url_accepts_one_photo(client):
    body = _upload(client)
    assert body["photo_id"].startswith("pho_")
    payload = b"\xff\xd8 jpeg bytes"
    resp = client.put(body["upload_url"], content=payload)
    assert resp.status_code == 200
    assert main.app.state.store.photos[body["photo_id"]].received_bytes == len(payload)


def test_photo_upload_needs_the_signature(client):
    url = _upload(client)["upload_url"]
    base = url.split("?")[0]
    for bad in (base, base + "?sig=wrong", base + "?sig=%C3%A9"):
        resp = client.put(bad, content=b"x")
        assert resp.status_code == 403
        assert resp.json()["error"]["code"] == "forbidden"


def test_photo_upload_expires(client):
    body = _upload(client)
    main.app.state.store.photos[body["photo_id"]].expires_at = 0
    assert client.put(body["upload_url"], content=b"x").status_code == 403


def test_photo_upload_rejects_empty_and_large_bodies(client):
    url = _upload(client)["upload_url"]
    assert client.put(url, content=b"").status_code == 400
    resp = client.put(url, content=b"x" * (MAX_PHOTO_BYTES + 1))
    assert resp.status_code == 413


# Photos to S3 (NAKSHA_PHOTOS_BUCKET) ----------------------------------------------------

BUCKET = "naksha-photos-test"


@pytest.fixture
def s3_photos(monkeypatch, tmp_path):
    """Photos go to a (fake) bucket, signed with fake keys: signing is local, nothing is sent."""
    monkeypatch.setenv("NAKSHA_PHOTOS_BUCKET", BUCKET)
    monkeypatch.setenv("AWS_REGION", "ap-south-1")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "AKIAEXAMPLEEXAMPLE00")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "example-secret-not-real")
    monkeypatch.delenv("AWS_SESSION_TOKEN", raising=False)
    monkeypatch.delenv("AWS_PROFILE", raising=False)
    monkeypatch.setenv("AWS_SHARED_CREDENTIALS_FILE", str(tmp_path / "none"))
    monkeypatch.setenv("AWS_CONFIG_FILE", str(tmp_path / "none"))
    photos_module._s3.cache_clear()
    yield
    photos_module._s3.cache_clear()


def test_s3_upload_url_is_a_presigned_put_for_the_photo_key(client, s3_photos):
    body = _upload(client)
    assert body["upload_url"].startswith(f"https://{BUCKET}.s3.ap-south-1.amazonaws.com/")
    url = urlsplit(body["upload_url"])
    photo = main.app.state.store.photos[body["photo_id"]]
    assert url.path == f"/{photo.s3_key}"
    assert photo.s3_key == f"projects/{photo.project_id}/photos/{body['photo_id']}"
    query = parse_qs(url.query)
    assert query["X-Amz-Algorithm"] == ["AWS4-HMAC-SHA256"]
    assert query["X-Amz-Expires"] == [str(store_module.UPLOAD_URL_TTL_S)]
    assert query["X-Amz-SignedHeaders"] == ["host"]
    assert query["X-Amz-Credential"][0].endswith("/ap-south-1/s3/aws4_request")
    assert "X-Amz-Signature" in query


def test_s3_upload_urls_differ_per_photo_and_project(client, s3_photos):
    first, second = _upload(client), _upload(client)
    assert first["photo_id"] != second["photo_id"]
    assert urlsplit(first["upload_url"]).path != urlsplit(second["upload_url"]).path


def test_stub_upload_is_off_when_photos_go_to_s3(client, s3_photos, monkeypatch):
    monkeypatch.delenv("NAKSHA_PHOTOS_BUCKET")
    stub = _upload(client)  # a stub URL, made while the stub was on
    monkeypatch.setenv("NAKSHA_PHOTOS_BUCKET", BUCKET)
    resp = client.put(stub["upload_url"], content=b"x")
    assert resp.status_code == 404
    assert main.app.state.store.photos[stub["photo_id"]].received_bytes is None
    monkeypatch.setenv("NAKSHA_PHOTOS_BUCKET", "Not_A_Bucket")
    assert client.put(stub["upload_url"], content=b"x").status_code == 404


@pytest.mark.parametrize("name", ["Not_A_Bucket", "a", "bucket..name", "-bucket", "x" * 64])
def test_malformed_bucket_name_is_a_server_error_and_uses_no_photo(client, monkeypatch, name):
    pid = new_project(client)
    monkeypatch.setenv("NAKSHA_PHOTOS_BUCKET", name)
    resp = client.post(f"/projects/{pid}/photos", headers=A)
    assert resp.status_code == 500
    assert resp.json()["error"]["code"] == "misconfigured"
    assert main.app.state.store.projects[pid].photo_count == 0


def test_signing_failure_is_retryable_and_gives_the_photo_back(client, s3_photos, monkeypatch):
    pid = new_project(client)

    def no_credentials(bucket, key):
        raise RuntimeError("Unable to locate credentials")

    monkeypatch.setattr(routes, "presigned_put", no_credentials)
    resp = client.post(f"/projects/{pid}/photos", headers=A)
    assert resp.status_code == 503
    assert resp.json()["error"] == {
        "code": "unavailable",
        "message": "photo upload is unavailable",
        "retryable": True,
    }
    assert main.app.state.store.projects[pid].photo_count == 0
    assert main.app.state.store.photos == {}


def test_s3_uploads_share_the_per_project_cap(client, s3_photos, monkeypatch):
    monkeypatch.setattr(store_module, "MAX_PHOTOS_PER_PROJECT", 2)
    pid = new_project(client)
    for _ in range(2):
        assert client.post(f"/projects/{pid}/photos", headers=A).status_code == 200
    resp = client.post(f"/projects/{pid}/photos", headers=A)
    assert resp.status_code == 429


def test_photos_are_capped_per_account_across_projects(client, s3_photos, monkeypatch):
    monkeypatch.setattr(store_module, "MAX_PHOTOS_PER_USER", 3)
    first, second = new_project(client), new_project(client)
    for pid in (first, first, second):
        assert client.post(f"/projects/{pid}/photos", headers=A).status_code == 200
    resp = client.post(f"/projects/{second}/photos", headers=A)
    assert resp.status_code == 429
    assert resp.json()["error"]["message"] == "too many photos for this account"
    other = new_project(client, B)
    bob = client.post(f"/projects/{other}/photos", headers=B)
    assert bob.status_code == 200  # the cap is per account


@pytest.mark.parametrize(
    ("project_id", "photo_id"),
    [
        ("prj_" + "0" * 32, "pho_../x"),
        ("../prj", "pho_" + "0" * 32),
        ("prj_ABC", "pho_" + "0" * 32),
    ],
)
def test_photo_key_refuses_anything_but_store_ids(project_id, photo_id):
    with pytest.raises(ValueError):
        photos_module.photo_key(project_id, photo_id)


# Not built yet: honest answers ---------------------------------------------------------


def test_quote_job_ends_in_not_implemented(client):
    pid = new_project(client)
    resp = client.post(
        f"/projects/{pid}/quotes", json={"s3_key": f"projects/{pid}/q.pdf"}, headers=A
    )
    job = finished_job(client, checked(resp, "/projects/{id}/quotes", "post", 202)["job_id"])
    assert job["status"] == "error"
    assert job["error"]["code"] == "not_implemented"
    assert "result" not in job


def test_negotiation_approval_finds_nothing_to_approve(client):
    resp = client.post("/negotiations/neg_1/approve", headers=A)
    assert resp.status_code == 404
    response_validator("/negotiations/{id}/approve", "post", 404).validate(resp.json())


def test_whatsapp_webhook_refuses_unverified_events(client):
    resp = client.post("/webhooks/whatsapp", json={"anything": 1})
    assert resp.status_code == 501
    response_validator("/webhooks/whatsapp", "post", 501).validate(resp.json())


# Jobs ---------------------------------------------------------------------------------


def test_other_users_jobs_look_missing(client):
    pid = new_project(client, A)
    job_id = client.post(f"/projects/{pid}/brief", json={"text": "x"}, headers=A).json()["job_id"]
    assert client.get(f"/jobs/{job_id}", headers=B).status_code == 404
    assert client.get("/jobs/job_unknown", headers=A).status_code == 404


def test_run_job_publishes_running_then_done():
    async def scenario():
        hub, queue = JobHub(), asyncio.Queue()
        job = Job(id="job_1", owner="a", project_id="p", kind="brief")
        hub.subscribe(job.id, queue)
        await run_job(hub, job, lambda: {"v": 1})
        return [queue.get_nowait() for _ in range(queue.qsize())]

    assert asyncio.run(scenario()) == [
        {"topic": "job/job_1", "data": {"status": "running"}},
        {"topic": "job/job_1", "data": {"status": "done", "result": {"v": 1}}},
    ]


def test_run_job_records_errors_without_leaking_details():
    def boom():
        raise RuntimeError("secret internals")

    def refused():
        raise ApiError(422, "invalid_plan", "plan failed validation: x")

    async def scenario(work):
        job = Job(id="j", owner="a", project_id="p", kind="k")
        await run_job(JobHub(), job, work)
        return job.view()

    crashed = asyncio.run(scenario(boom))
    assert crashed["error"]["code"] == "internal"
    assert "secret" not in crashed["error"]["message"]
    assert asyncio.run(scenario(refused))["error"] == {
        "code": "invalid_plan",
        "message": "plan failed validation: x",
        "retryable": False,
    }


def test_full_subscriber_queue_drops_updates_instead_of_blocking():
    async def scenario():
        hub, queue = JobHub(), asyncio.Queue(maxsize=1)
        job = Job(id="j", owner="a", project_id="p", kind="k")
        hub.subscribe(job.id, queue)
        await run_job(hub, job, lambda: {})
        return queue.qsize()

    assert asyncio.run(scenario()) == 1


def test_invalid_plans_are_never_stored():
    s = Store()
    project = s.create_project("a")
    bad = copy.deepcopy(s.fixtures.plans["2bhk"])
    bad["floors"][0]["walls"][0]["to"] = bad["floors"][0]["walls"][0]["from"]
    with pytest.raises(ApiError) as exc:
        s.add_design(project, bad, "fixture")
    assert exc.value.code == "invalid_plan"
    assert project.designs == {}


def test_stored_designs_do_not_share_state_with_fixtures():
    s = Store()
    project = s.create_project("a")
    s.add_design(project, s.fixtures.plans["2bhk"], "fixture")
    project.designs[1]["units"] = "changed"
    assert s.fixtures.plans["2bhk"]["units"] == "m"


def test_per_user_project_limit(client, monkeypatch):
    monkeypatch.setattr(store_module, "MAX_PROJECTS_PER_USER", 2)
    new_project(client, A)
    new_project(client, A)
    resp = client.post("/projects", headers=A)
    assert resp.status_code == 429
    assert resp.json()["error"]["code"] == "limit_reached"
    new_project(client, B)  # other users are unaffected


# WebSocket ----------------------------------------------------------------------------


def _ws_auth(ws):
    ws.send_json({"action": "auth", "token": "dev-alice"})
    assert ws.receive_json() == {"ack": "auth"}


def test_ws_sends_the_job_status_on_subscribe(client):
    pid = new_project(client)
    job_id = client.post(f"/projects/{pid}/brief", json={"text": "x"}, headers=A).json()["job_id"]
    with client.websocket_connect("/ws") as ws:
        _ws_auth(ws)
        ws.send_json({"action": "subscribe", "topic": f"job/{job_id}"})
        message = ws.receive_json()
    assert message["topic"] == f"job/{job_id}"
    response_validator("/jobs/{job_id}", "get", 200).validate(message["data"])
    assert message["data"]["status"] == "done"


def test_ws_pushes_updates_to_subscribers(client):
    store, hub = main.app.state.store, main.app.state.hub
    pid = new_project(client)
    job = store.create_job("alice", pid, "brief")
    with client.websocket_connect("/ws") as ws:
        _ws_auth(ws)
        ws.send_json({"action": "subscribe", "topic": f"job/{job.id}"})
        assert ws.receive_json()["data"] == {"status": "queued"}
        job.status = "running"
        client.portal.call(hub.publish, job)  # publish on the app's event loop
        assert ws.receive_json()["data"] == {"status": "running"}
        ws.send_json({"action": "unsubscribe", "topic": f"job/{job.id}"})
        ws.send_json({"action": "subscribe", "topic": "job/x"})  # round-trip to sync
        assert ws.receive_json()["error"]["code"] == "not_found"
        assert hub.subscriber_count(job.id) == 0


@pytest.mark.parametrize(
    "first",
    [
        {"action": "auth", "token": "dev-Alice"},
        {"action": "auth"},
        {"action": "subscribe", "topic": "job/x"},
        "not json",
    ],
)
def test_ws_closes_without_a_valid_auth_frame(client, first):
    with client.websocket_connect("/ws") as ws:
        if isinstance(first, str):
            ws.send_text(first)
        else:
            ws.send_json(first)
        assert ws.receive_json()["error"]["code"] == "unauthorized"
        with pytest.raises(WebSocketDisconnect) as exc:
            ws.receive_json()
    assert exc.value.code == 4401


def test_ws_hides_other_users_jobs_and_rejects_bad_frames(client):
    pid = new_project(client, B)
    job_id = client.post(f"/projects/{pid}/brief", json={"text": "x"}, headers=B).json()["job_id"]
    with client.websocket_connect("/ws") as ws:
        _ws_auth(ws)
        ws.send_json({"action": "subscribe", "topic": f"job/{job_id}"})
        assert ws.receive_json()["error"]["code"] == "not_found"
        ws.send_text("[]")
        assert ws.receive_json()["error"]["code"] == "bad_frame"
        ws.send_json({"action": "dance", "topic": "job/x"})
        assert ws.receive_json()["error"]["code"] == "bad_frame"
        ws.send_json({"action": "subscribe", "topic": "design/x"})
        assert ws.receive_json()["error"]["code"] == "bad_topic"
    assert main.app.state.hub.subscriber_count(job_id) == 0


def test_ws_closes_on_oversized_frames(client):
    with client.websocket_connect("/ws") as ws:
        _ws_auth(ws)
        ws.send_text("x" * 5000)
        with pytest.raises(WebSocketDisconnect) as exc:
            ws.receive_json()
    assert exc.value.code == 1009


def test_ws_is_closed_when_dev_auth_is_off(client, monkeypatch):
    monkeypatch.delenv("NAKSHA_DEV_AUTH")
    with client.websocket_connect("/ws") as ws:
        ws.send_json({"action": "auth", "token": "dev-alice"})
        assert ws.receive_json()["error"]["code"] == "unauthorized"
        with pytest.raises(WebSocketDisconnect) as exc:
            ws.receive_json()
    assert exc.value.code == 4401


def _regular_ring(corners: int) -> list[list[float]]:
    ring = [
        [
            77 + 0.001 * math.cos(2 * math.pi * i / corners),
            12 + 0.001 * math.sin(2 * math.pi * i / corners),
        ]
        for i in range(corners)
    ]
    return [*ring, ring[0]]


def test_input_limits_match_the_cr4_proposal(client):
    pid = new_project(client)
    assert (
        client.post(f"/projects/{pid}/brief", json={"text": "x" * 4000}, headers=A).status_code
        == 202
    )
    # 63 corners + the closing position = 64 positions: the limit. One more corner is refused.
    assert (
        client.post(f"/projects/{pid}/plot", json=_plot([_regular_ring(63)]), headers=A).status_code
        == 204
    )
    resp = client.post(f"/projects/{pid}/plot", json=_plot([_regular_ring(64)]), headers=A)
    assert resp.status_code == 422
    assert "coordinates" in resp.json()["error"]["message"]


# Review fixes ----------------------------------------------------------------------------


@pytest.mark.parametrize("marker", ["ECS_CONTAINER_METADATA_URI_V4", "AWS_EXECUTION_ENV"])
def test_dev_auth_is_ignored_when_deployed(client, monkeypatch, marker):
    monkeypatch.setenv(marker, "x")
    assert client.post("/projects", headers=A).status_code == 401


@pytest.mark.parametrize(
    ("env", "status"), [("prod", 401), ("staging", 401), ("", 401), ("local", 200), ("TEST", 200)]
)
def test_dev_auth_follows_naksha_env(client, monkeypatch, env, status):
    monkeypatch.setenv("NAKSHA_ENV", env)
    assert client.post("/projects", headers=A).status_code == status


@pytest.mark.parametrize(
    "path", ["/projects/{pid}/care", "/projects/{pid}/deviations", "/projects/{pid}/boq"]
)
def test_site_data_is_empty_before_the_first_design(client, path):
    pid = new_project(client)
    body = client.get(path.format(pid=pid), headers=A).json()
    assert body in ([], {"stages": [], "care_tasks": []})


def test_site_data_only_names_elements_of_the_latest_design(client):
    pid = designed_project(client, "G+1 villa")  # sample deviations/care name 2BHK elements
    assert client.get(f"/projects/{pid}/deviations", headers=A).json() == []
    care = checked(
        client.get(f"/projects/{pid}/care", headers=A), "/projects/{id}/care", "get", 200
    )
    assert care["care_tasks"] == []
    assert care["stages"]


@pytest.mark.parametrize(
    "key",
    [
        "q.pdf",
        "projects/{other}/q.pdf",
        "projects/{pid}/",
        "projects/{pid}/../{other}/q.pdf",
        "projects/{pid}//q.pdf",
        "projects/{pid}/./q.pdf",
        "projects/{pid}/a\\b.pdf",
        "/projects/{pid}/q.pdf",
    ],
)
def test_s3_keys_must_stay_inside_the_project(client, key):
    pid, other = new_project(client), new_project(client, B)
    key = key.format(pid=pid, other=other)
    for path, body in (("quotes", {"s3_key": key}), ("brief", {"audio_s3_key": key})):
        resp = client.post(f"/projects/{pid}/{path}", json=body, headers=A)
        assert resp.status_code == 422, (path, key)
    assert not main.app.state.store.jobs


def test_brief_may_carry_text_and_audio(client):
    pid = new_project(client)
    body = {"text": "G+1", "audio_s3_key": f"projects/{pid}/a.m4a"}
    job_id = client.post(f"/projects/{pid}/brief", json=body, headers=A).json()["job_id"]
    assert finished_job(client, job_id)["status"] == "done"


def test_negotiations_of_other_users_look_missing(client):
    main.app.state.store.negotiations["neg_1"] = Negotiation(
        id="neg_1", owner="alice", project_id="p"
    )
    assert client.post("/negotiations/neg_1/approve", headers=B).status_code == 404
    resp = client.post("/negotiations/neg_1/approve", headers=A)
    assert resp.status_code == 501  # exists and is Alice's, but approval is not built


def test_large_bodies_are_refused_before_parsing(client):
    big = b'{"text": "' + b"x" * (70 * 1024) + b'"}'
    resp = client.post(
        "/projects/p/brief", content=big, headers={"Content-Type": "application/json"}
    )
    assert resp.status_code == 413
    assert resp.json()["error"]["code"] == "too_large"


def test_large_chunked_bodies_are_refused(client):
    def chunks():
        for _ in range(100):
            yield b"x" * 1024

    pid = new_project(client)
    resp = client.post(
        f"/projects/{pid}/brief",
        content=chunks(),
        headers={**A, "Content-Type": "application/json"},
    )
    assert resp.status_code in (400, 413)  # FastAPI may report the aborted read as 400
    assert set(resp.json()) == {"error"}


def test_unexpected_errors_use_the_contract_shape(monkeypatch):
    def broken(*_):
        raise RuntimeError("secret internals")

    monkeypatch.setenv("NAKSHA_DEV_AUTH", "1")
    monkeypatch.setenv("NAKSHA_ENV", "test")
    monkeypatch.setattr(main.app.state, "store", Store())
    monkeypatch.setattr(Store, "create_project", broken)
    with TestClient(main.app, raise_server_exceptions=False) as c:
        resp = c.post("/projects", headers=A)
    assert resp.status_code == 500
    assert resp.json() == {
        "error": {"code": "internal", "message": "internal server error", "retryable": True}
    }


def test_coordinates_must_be_numbers_not_strings(client):
    pid = new_project(client)
    body = copy.deepcopy(PLOT)
    body["polygon_geojson"]["coordinates"][0][1] = ["77.001", "12.0"]
    assert client.post(f"/projects/{pid}/plot", json=body, headers=A).status_code == 422


def test_upload_url_uses_the_configured_public_base(client, monkeypatch):
    monkeypatch.setenv("NAKSHA_PUBLIC_BASE_URL", "https://api.example.test/")
    pid = new_project(client)
    url = client.post(f"/projects/{pid}/photos", headers={**A, "Host": "evil.example"}).json()[
        "upload_url"
    ]
    assert url.startswith("https://api.example.test/internal/stub/uploads/pho_")
    assert "?sig=" in url


def test_finished_jobs_are_forgotten_at_the_cap(client, monkeypatch):
    monkeypatch.setattr(store_module, "MAX_JOBS_PER_USER", 3)
    pid = new_project(client)
    ids = [
        client.post(
            f"/projects/{pid}/quotes", json={"s3_key": f"projects/{pid}/q"}, headers=A
        ).json()["job_id"]
        for _ in range(5)
    ]
    assert all(ids)
    assert client.get(f"/jobs/{ids[0]}", headers=A).status_code == 404  # oldest finished, forgotten
    assert client.get(f"/jobs/{ids[-1]}", headers=A).status_code == 200


def test_unfinished_jobs_hold_the_cap():
    s = Store()
    store_module_cap = store_module.MAX_JOBS_PER_USER
    try:
        store_module.MAX_JOBS_PER_USER = 2
        s.create_job("a", "p", "k")
        s.create_job("a", "p", "k")
        with pytest.raises(ApiError) as exc:
            s.create_job("a", "p", "k")
        assert exc.value.status == 429
        assert exc.value.retryable
    finally:
        store_module.MAX_JOBS_PER_USER = store_module_cap


def test_cancelled_jobs_end_in_error():
    async def scenario():
        job = Job(id="j", owner="a", project_id="p", kind="k")
        task = asyncio.create_task(run_job(JobHub(), job, lambda: {}, delay_s=5))
        await asyncio.sleep(0.01)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        return job.view()

    assert asyncio.run(scenario())["error"]["code"] == "cancelled"


def test_final_status_gets_through_a_full_queue():
    async def scenario():
        hub, queue = JobHub(), asyncio.Queue(maxsize=1)
        job = Job(id="j", owner="a", project_id="p", kind="k")
        hub.subscribe(job.id, queue)
        await run_job(hub, job, lambda: {"v": 1})
        return queue.get_nowait()

    assert asyncio.run(scenario())["data"]["status"] == "done"


def test_ws_streams_a_real_job_run(client):
    store, hub = main.app.state.store, main.app.state.hub
    pid = new_project(client)
    job = store.create_job("alice", pid, "brief")
    with client.websocket_connect("/ws") as ws:
        _ws_auth(ws)
        ws.send_json({"action": "subscribe", "topic": f"job/{job.id}"})
        assert ws.receive_json()["data"] == {"status": "queued"}
        client.portal.start_task_soon(run_job, hub, job, lambda: {"v": 7}, 0.05)
        assert ws.receive_json()["data"] == {"status": "running"}
        assert ws.receive_json()["data"] == {"status": "done", "result": {"v": 7}}


def test_ws_closes_on_binary_frames(client):
    with client.websocket_connect("/ws") as ws:
        _ws_auth(ws)
        ws.send_bytes(b"\x00\x01")
        with pytest.raises(WebSocketDisconnect) as exc:
            ws.receive_json()
    assert exc.value.code == 1003


def test_ws_binary_auth_frame_is_refused(client):
    with client.websocket_connect("/ws") as ws:
        ws.send_bytes(b"{}")
        with pytest.raises(WebSocketDisconnect) as exc:
            ws.receive_json()
    assert exc.value.code == 4401


def test_ws_subscription_limit(client):
    store = main.app.state.store
    pid = new_project(client)
    jobs = [store.create_job("alice", pid, "k") for _ in range(MAX_SUBSCRIPTIONS + 1)]
    with client.websocket_connect("/ws") as ws:
        _ws_auth(ws)
        for job in jobs[:-1]:
            ws.send_json({"action": "subscribe", "topic": f"job/{job.id}"})
            assert ws.receive_json()["data"]["status"] == "queued"
        ws.send_json({"action": "subscribe", "topic": f"job/{jobs[-1].id}"})
        assert ws.receive_json()["error"]["code"] == "limit_reached"


def test_ws_connections_per_user_are_capped(client):
    sockets = []
    try:
        for _ in range(MAX_CONNECTIONS_PER_USER):
            ws = client.websocket_connect("/ws").__enter__()
            _ws_auth(ws)
            sockets.append(ws)
        with client.websocket_connect("/ws") as extra:
            _ws_auth(extra)
            assert extra.receive_json()["error"]["code"] == "limit_reached"
            with pytest.raises(WebSocketDisconnect) as exc:
                extra.receive_json()
        assert exc.value.code == 4429
        with client.websocket_connect("/ws") as bob:  # other users are unaffected
            bob.send_json({"action": "auth", "token": "dev-bob"})
            assert bob.receive_json() == {"ack": "auth"}
    finally:
        for ws in sockets:
            ws.__exit__(None, None, None)
    assert main.app.state.ws_connections.total == 0
    assert main.app.state.ws_connections.per_user == {}


# Brief jobs through the orchestrator agent (S1.2) -------------------------------------------


class FakeOrchestrator:
    def __init__(self, reply=None, exc=None):
        self.reply, self.exc, self.payloads = reply, exc, []

    def invoke(self, payload):
        self.payloads.append(payload)
        if self.exc:
            raise self.exc
        return self.reply


def brief_job(client, fake, monkeypatch, text="G+1 villa", source="fixture"):
    monkeypatch.setattr(routes, "orchestrator_client_provider", lambda: fake)
    pid = new_project(client)
    job_id = client.post(f"/projects/{pid}/brief", json={"text": text}, headers=A).json()["job_id"]
    return pid, finished_job(client, job_id, source=source)


def test_brief_uses_the_orchestrator_plan(client, monkeypatch):
    plan = load_fixture("plan_g1_villa.json")
    fake = FakeOrchestrator({"plan_json": plan, "data_source": "fixture", "reply": "ok"})
    pid, job = brief_job(client, fake, monkeypatch, "G+1 villa")
    assert fake.payloads == [{"brief": "G+1 villa"}]
    assert job["result"] == {"project_id": pid, "v": 1, "data_source": "fixture"}
    assert client.get(f"/projects/{pid}/designs/1", headers=A).json()["plan_json"] == plan


@pytest.mark.parametrize(
    ("fake", "code", "retryable"),
    [
        (FakeOrchestrator(exc=AgentCallError("down")), "agent_unavailable", True),
        (
            FakeOrchestrator({"error": {"code": "no_design", "message": "m", "retryable": True}}),
            "no_design",
            True,
        ),
        (FakeOrchestrator({"reply": "no plan"}), "bad_agent_reply", True),
        (
            FakeOrchestrator({"plan_json": {"units": "m"}, "data_source": "real!"}),
            "bad_agent_reply",
            True,
        ),
        (
            FakeOrchestrator(
                {"plan_json": {"units": "ft", "floors": []}, "data_source": "fixture"}
            ),
            "invalid_plan",
            False,
        ),
        (
            FakeOrchestrator(
                {
                    "plan_json": {"units": "m", "floors": [], "pad": "x" * (1024 * 1024)},
                    "data_source": "fixture",
                }
            ),
            "bad_agent_reply",
            True,
        ),
    ],
)
def test_orchestrator_failures_end_the_job_in_error(client, monkeypatch, fake, code, retryable):
    pid, job = brief_job(client, fake, monkeypatch)
    assert job["status"] == "error"
    assert job["error"]["code"] == code
    assert job["error"]["retryable"] is retryable
    assert main.app.state.store.projects[pid].designs == {}  # nothing unvalidated is stored


def test_brief_accepts_a_model_plan_and_labels_it(client, monkeypatch):
    plan = load_fixture("plan_2bhk.json")  # stands in for a model-made plan
    fake = FakeOrchestrator({"plan_json": plan, "data_source": "model", "reply": "ok"})
    pid, job = brief_job(client, fake, monkeypatch, "2BHK", source="model")
    assert job["result"] == {"project_id": pid, "v": 1, "data_source": "model"}
    resp = client.get(f"/projects/{pid}/designs/1", headers=A)
    assert resp.json()["plan_json"] == plan
    # The plan is the model's, the findings beside it are still samples.
    assert resp.headers["X-Naksha-Data-Source"] == "fixture, model"
    findings = client.get(f"/projects/{pid}/designs/1/findings", headers=A)
    assert findings.headers["X-Naksha-Data-Source"] == "fixture"


def test_fixture_designs_are_labelled_fixture_only(client, monkeypatch):
    fake = FakeOrchestrator({"plan_json": load_fixture("plan_2bhk.json"), "data_source": "fixture"})
    pid, _ = brief_job(client, fake, monkeypatch, "2BHK")
    resp = client.get(f"/projects/{pid}/designs/1", headers=A)
    assert resp.headers["X-Naksha-Data-Source"] == "fixture"


def test_an_edit_keeps_the_source_of_its_base_version(client, monkeypatch):
    fake = FakeOrchestrator({"plan_json": load_fixture("plan_2bhk.json"), "data_source": "model"})
    pid, _ = brief_job(client, fake, monkeypatch, "2BHK", source="model")
    resp = client.post(
        f"/projects/{pid}/designs/1/edit", json={"text": "bigger kitchen"}, headers=A
    )
    job = finished_job(client, resp.json()["job_id"], source="model")
    assert job["result"] == {"project_id": pid, "v": 2, "data_source": "model"}
    store = main.app.state.store
    assert store.design_source("alice", pid, 2) == "model"


def test_design_sources_are_checked_and_owned():
    s = Store()
    project = s.create_project("a")
    with pytest.raises(ValueError):
        s.add_design(project, s.fixtures.plans["2bhk"], "real")
    assert project.designs == {}
    s.add_design(project, s.fixtures.plans["2bhk"], "model")
    assert s.design_source("a", project.id, 1) == "model"
    with pytest.raises(ApiError):
        s.design_source("b", project.id, 1)
    with pytest.raises(ApiError):
        s.design_source("a", project.id, 2)


def test_agent_error_text_is_never_shown_to_users(client, monkeypatch):
    fake = FakeOrchestrator({"error": {"code": "<script>", "message": "internal: db password x"}})
    _, job = brief_job(client, fake, monkeypatch)
    assert job["error"] == {
        "code": "agent_error",
        "message": "the design agent failed",
        "retryable": True,
    }


def test_running_briefs_are_capped_for_everyone_together(client, monkeypatch):
    store = main.app.state.store
    pid = new_project(client)
    for i in range(routes.MAX_ACTIVE_BRIEFS_TOTAL):
        store.create_job(f"user{i}", pid, "brief")  # other users' queued designs
    resp = client.post(f"/projects/{pid}/brief", json={"text": "x"}, headers=A)
    assert resp.status_code == 503
    assert resp.json()["error"] == {
        "code": "busy",
        "message": "too many designs are running; try again in a minute",
        "retryable": True,
    }


def test_job_status_of_a_failed_design_is_labelled_fixture(client, monkeypatch):
    fake = FakeOrchestrator(exc=AgentCallError("down"))
    _, job = brief_job(client, fake, monkeypatch, source="fixture")
    assert job["status"] == "error"


def test_active_briefs_per_user_are_capped(client, monkeypatch):
    store = main.app.state.store
    pid = new_project(client)
    for _ in range(routes.MAX_ACTIVE_BRIEFS):
        store.create_job("alice", pid, "brief")  # still queued
    resp = client.post(f"/projects/{pid}/brief", json={"text": "x"}, headers=A)
    assert resp.status_code == 429
    assert resp.json()["error"]["retryable"] is True
    other = new_project(client, B)
    assert client.post(f"/projects/{other}/brief", json={"text": "x"}, headers=B).status_code == 202


def test_voice_briefs_are_not_sent_to_the_agent_yet(client, monkeypatch):
    monkeypatch.setattr(routes, "orchestrator_client_provider", lambda: FakeOrchestrator({}))
    pid = new_project(client)
    body = {"audio_s3_key": f"projects/{pid}/a.m4a"}
    resp = client.post(f"/projects/{pid}/brief", json=body, headers=A)
    assert resp.status_code == 501
    assert not main.app.state.store.jobs


def test_misconfigured_orchestrator_url_is_a_500(client, monkeypatch):
    monkeypatch.setenv("ORCHESTRATOR_URL", "http://example.com:8080")
    pid = new_project(client)
    resp = client.post(f"/projects/{pid}/brief", json={"text": "x"}, headers=A)
    assert resp.status_code == 500
    assert resp.json()["error"]["code"] == "misconfigured"


def test_orchestrator_client_selection(monkeypatch):
    monkeypatch.delenv("ORCHESTRATOR_RUNTIME_ARN", raising=False)
    monkeypatch.delenv("ORCHESTRATOR_URL", raising=False)
    assert routes.get_orchestrator_client() is None
    monkeypatch.setenv("ORCHESTRATOR_URL", "http://localhost:8081")
    assert isinstance(routes.get_orchestrator_client(), LocalAgentClient)
    monkeypatch.setenv(
        "ORCHESTRATOR_RUNTIME_ARN", "arn:aws:bedrock-agentcore:ap-south-1:123456789012:runtime/o"
    )
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    assert isinstance(routes.get_orchestrator_client(), AgentCoreClient)


def test_walking_skeleton_api_to_orchestrator_runtime(client, monkeypatch):
    """Brief -> API job -> HTTP -> orchestrator AgentCore app -> Strands loop -> tool -> plan."""
    model = ScriptedModel(
        [{"tool": "design_home", "input": {"brief": "G+1 villa"}}, {"text": "A sample villa."}]
    )
    monkeypatch.setattr(orchestrator_app, "agent_factory", lambda: build_orchestrator(model))
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    server = uvicorn.Server(
        uvicorn.Config(orchestrator_app.app, host="127.0.0.1", port=port, log_level="warning")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 10
        while not server.started:
            assert time.monotonic() < deadline, "orchestrator runtime did not start"
            time.sleep(0.02)
        monkeypatch.setenv("ORCHESTRATOR_URL", f"http://127.0.0.1:{port}")
        pid = new_project(client)
        job_id = client.post(
            f"/projects/{pid}/brief", json={"text": "G+1 villa"}, headers=A
        ).json()["job_id"]
        job = finished_job(client, job_id)
    finally:
        server.should_exit = True
        thread.join(timeout=10)
    assert job == {
        "status": "done",
        "result": {"project_id": pid, "v": 1, "data_source": "fixture"},
    }
    design = client.get(f"/projects/{pid}/designs/1", headers=A).json()
    assert design["plan_json"] == load_fixture("plan_g1_villa.json")
    assert model.requests[0]["tools"] == ["design_home"]


# Follow-up questions (S2.2, CR-20) -----------------------------------------------------------

FULL_BRIEF = "2BHK, ground floor only, 30x40 ft plot, east facing, with car parking"


def post_brief(client, pid, body):
    resp = client.post(f"/projects/{pid}/brief", json=body, headers=A)
    job_id = checked(resp, "/projects/{id}/brief", "post", 202)["job_id"]
    return finished_job(client, job_id)


@pytest.mark.questions
def test_a_complete_brief_is_designed_straight_away(client):
    pid = new_project(client)
    job = post_brief(client, pid, {"text": FULL_BRIEF})
    assert job["result"] == {"project_id": pid, "v": 1, "data_source": "fixture"}


@pytest.mark.questions
def test_missing_facts_come_back_as_fixed_questions(client):
    pid = new_project(client)
    job = post_brief(client, pid, {"text": "A nice home for my parents"})
    assert job["status"] == "done"
    result = job["result"]
    assert set(result) == {"project_id", "questions"}  # no design version yet
    assert [q["id"] for q in result["questions"]] == [
        "plot_size",
        "floors",
        "bedrooms",
        "facing",
        "parking",
    ]
    assert result["questions"][0]["text"] == facts.QUESTIONS[0].text
    assert main.app.state.store.projects[pid].designs == {}


@pytest.mark.questions
def test_only_the_missing_facts_are_asked(client):
    pid = new_project(client)
    job = post_brief(client, pid, {"text": "3BHK G+1 on a 30x50 plot with parking"})
    assert [q["id"] for q in job["result"]["questions"]] == ["facing"]


@pytest.mark.questions
def test_answers_complete_the_waiting_brief_and_design_goes_ahead(client, monkeypatch):
    seen = []
    real_key = routes.fixture_key_for_brief

    def spy(brief):
        seen.append(brief)
        return real_key(brief)

    monkeypatch.setattr(routes, "fixture_key_for_brief", spy)
    pid = new_project(client)
    post_brief(client, pid, {"text": "A home for my family"})
    answers = {"plot_size": "30 x 40 ft", "floors": "G+1", "bedrooms": "3"}
    job = post_brief(client, pid, {"answers": answers})
    assert job["result"]["v"] == 1
    assert seen[-1] == (
        "A home for my family\n\nOwner's answers to follow-up questions:\n"
        "- Plot size: 30 x 40 ft\n- Floors: G+1\n- Bedrooms: 3"
    )
    assert main.app.state.store.projects[pid].pending_brief is None
    design = client.get(f"/projects/{pid}/designs/1", headers=A).json()
    assert len(design["plan_json"]["floors"]) == 2  # "G+1" from the answers was used


@pytest.mark.questions
def test_answers_are_asked_for_once_only(client):
    pid = new_project(client)
    post_brief(client, pid, {"text": "A home"})
    job = post_brief(client, pid, {"answers": {"bedrooms": "2"}})  # still vague, design anyway
    assert job["result"]["v"] == 1


@pytest.mark.questions
def test_answers_with_new_text_replace_the_waiting_brief(client, monkeypatch):
    seen = []
    monkeypatch.setattr(routes, "fixture_key_for_brief", lambda b: seen.append(b) or "2bhk")
    pid = new_project(client)
    post_brief(client, pid, {"text": "A home"})
    post_brief(client, pid, {"text": "A small home", "answers": {"bedrooms": "2"}})
    assert seen[-1].startswith("A small home\n\n")


def test_answers_without_a_waiting_brief_are_refused(client):
    pid = new_project(client)
    resp = client.post(f"/projects/{pid}/brief", json={"answers": {"bedrooms": "2"}}, headers=A)
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "no_pending_brief"
    assert not main.app.state.store.jobs


@pytest.mark.parametrize(
    "answers",
    [
        {},
        {"budget": "50 lakh"},
        {"bedrooms": ""},
        {"bedrooms": "   "},
        {"bedrooms": "x" * 201},
        {"bedrooms": 2},
        {"bedrooms": None},
        {f"q{i}": "a" for i in range(6)},
    ],
)
def test_bad_answers_are_refused(client, answers):
    pid = new_project(client)
    resp = client.post(f"/projects/{pid}/brief", json={"text": "x", "answers": answers}, headers=A)
    assert resp.status_code == 422


def test_answers_null_is_refused(client):
    pid = new_project(client)
    resp = client.post(f"/projects/{pid}/brief", json={"text": "x", "answers": None}, headers=A)
    assert resp.status_code == 422


@pytest.mark.questions
def test_questions_with_the_orchestrator_never_call_it(client, monkeypatch):
    fake = FakeOrchestrator({"plan_json": load_fixture("plan_2bhk.json"), "data_source": "model"})
    monkeypatch.setattr(routes, "orchestrator_client_provider", lambda: fake)
    pid = new_project(client)
    job = post_brief(client, pid, {"text": "A home"})
    assert "questions" in job["result"]
    assert fake.payloads == []  # no model spend before the facts are in
    resp = client.post(
        f"/projects/{pid}/brief",
        json={"answers": {"plot_size": "30x40", "floors": "G", "bedrooms": "2"}},
        headers=A,
    )
    finished_job(client, resp.json()["job_id"], source="model")
    assert fake.payloads[0]["brief"].startswith("A home\n\nOwner's answers")


@pytest.mark.questions
def test_a_second_answer_post_cannot_reuse_the_waiting_brief(client):
    pid = new_project(client)
    post_brief(client, pid, {"text": "A home"})
    first = client.post(f"/projects/{pid}/brief", json={"answers": {"bedrooms": "2"}}, headers=A)
    second = client.post(f"/projects/{pid}/brief", json={"answers": {"bedrooms": "3"}}, headers=A)
    assert first.status_code == 202
    assert second.status_code == 409  # settled at submit time, not when the job runs


@pytest.mark.questions
def test_a_new_complete_brief_replaces_a_waiting_one(client):
    pid = new_project(client)
    post_brief(client, pid, {"text": "A home"})
    post_brief(client, pid, {"text": FULL_BRIEF})
    resp = client.post(f"/projects/{pid}/brief", json={"answers": {"bedrooms": "2"}}, headers=A)
    assert resp.status_code == 409


@pytest.mark.questions
def test_the_question_step_is_the_real_one_when_marked():
    assert routes.questions_for is facts.questions_for


# F1.5 design edits through the orchestrator ------------------------------------------------


def edit_job(client, fake, monkeypatch, text="Make bed1 a study", source="model"):
    pid = designed_project(client)  # v1 from fixtures, before the agent is switched on
    monkeypatch.setattr(routes, "orchestrator_client_provider", lambda: fake)
    resp = client.post(f"/projects/{pid}/designs/1/edit", json={"text": text}, headers=A)
    job_id = checked(resp, "/projects/{id}/designs/{v}/edit", "post", 202)["job_id"]
    return pid, finished_job(client, job_id, source=source)


def test_edit_sends_the_base_plan_and_request_and_stores_the_model_plan(client, monkeypatch):
    edited = load_fixture("plan_g1_villa.json")
    fake = FakeOrchestrator({"plan_json": edited, "data_source": "model", "reply": ""})
    pid, job = edit_job(client, fake, monkeypatch)
    v1 = client.get(f"/projects/{pid}/designs/1", headers=A).json()["plan_json"]
    assert fake.payloads == [{"edit": {"plan_json": v1, "instruction": "Make bed1 a study"}}]
    assert job["result"] == {"project_id": pid, "v": 2, "data_source": "model"}
    resp = client.get(f"/projects/{pid}/designs/2", headers=A)
    assert (
        checked(resp, "/projects/{id}/designs/{v}", "get", 200, "fixture, model")["plan_json"]
        == edited
    )  # the plan is the model's; the findings next to it are still fixtures


@pytest.mark.parametrize(
    ("code", "message", "retryable"),
    [
        ("edit_unavailable", "design edits are not available yet", False),
        ("not_editable", "this design cannot be edited automatically", False),
        ("bad_base", "the design to edit is not a valid plan", False),
        ("design_failed", "the design agent could not make a valid plan; try again", True),
    ],
)
def test_edit_agent_errors_reach_the_owner_in_our_words(
    client, monkeypatch, code, message, retryable
):
    reply = {"error": {"code": code, "message": "agent text, internal", "retryable": False}}
    pid, job = edit_job(client, FakeOrchestrator(reply), monkeypatch, source="fixture")
    assert job["status"] == "error"
    assert job["error"] == {"code": code, "message": message, "retryable": retryable}
    assert client.get(f"/projects/{pid}/designs/2", headers=A).status_code == 404


def test_an_invalid_edited_plan_is_never_stored(client, monkeypatch):
    fake = FakeOrchestrator({"plan_json": {"units": "ft", "floors": []}, "data_source": "model"})
    pid, job = edit_job(client, fake, monkeypatch, source="fixture")
    assert job["error"]["code"] == "invalid_plan"
    assert client.get(f"/projects/{pid}/designs/2", headers=A).status_code == 404


def test_edits_and_briefs_share_the_per_user_cap(client, monkeypatch):
    store = main.app.state.store
    pid = designed_project(client)
    fake = FakeOrchestrator({})
    monkeypatch.setattr(routes, "orchestrator_client_provider", lambda: fake)
    for _ in range(routes.MAX_ACTIVE_BRIEFS):
        store.create_job("alice", pid, "edit")  # queued edits
    jobs_before = len(store.jobs)
    resp = client.post(f"/projects/{pid}/brief", json={"text": "x"}, headers=A)
    assert resp.status_code == 429
    resp = client.post(f"/projects/{pid}/designs/1/edit", json={"text": "x"}, headers=A)
    assert resp.status_code == 429
    assert len(store.jobs) == jobs_before, "a refused edit starts no job"
    assert fake.payloads == []


def test_edits_count_towards_the_global_cap(client, monkeypatch):
    store = main.app.state.store
    pid = designed_project(client)
    for i in range(routes.MAX_ACTIVE_BRIEFS_TOTAL):
        store.create_job(f"user{i}", pid, "brief" if i % 2 else "edit")
    resp = client.post(f"/projects/{pid}/designs/1/edit", json={"text": "x"}, headers=A)
    assert resp.status_code == 503
    assert resp.json()["error"]["code"] == "busy"


def test_edit_with_a_misconfigured_orchestrator_is_a_500_and_starts_no_job(client, monkeypatch):
    pid = designed_project(client)
    monkeypatch.setenv("ORCHESTRATOR_URL", "http://example.com:8080")
    resp = client.post(f"/projects/{pid}/designs/1/edit", json={"text": "x"}, headers=A)
    assert resp.status_code == 500
    assert resp.json()["error"]["code"] == "misconfigured"
    assert len(main.app.state.store.jobs) == 1  # only the brief


def test_edit_end_to_end_through_the_real_orchestrator_runtime(client, monkeypatch):
    """API -> orchestrator.handle -> Architect (scripted model) -> validated v2."""
    from agents.architect import design as design_module
    from agents.architect.decompile import plan_to_layout

    pid = designed_project(client)  # fixture 2BHK
    v1 = client.get(f"/projects/{pid}/designs/1", headers=A).json()["plan_json"]
    layout = plan_to_layout(v1)
    bedroom = next(r for r in layout["floors"][0]["rooms"] if r["type"] == "bedroom")
    bedroom["type"] = "study"
    architect = ScriptedModel([{"text": json.dumps(layout)}], model_id="arch-model")
    monkeypatch.setattr(design_module, "model_provider", lambda: architect)

    class InProcess:
        def invoke(self, payload):
            return orchestrator_app.handle(payload, lambda: pytest.fail("no orchestrator model"))

    monkeypatch.setattr(routes, "orchestrator_client_provider", lambda: InProcess())
    resp = client.post(
        f"/projects/{pid}/designs/1/edit", json={"text": "Make one bedroom a study"}, headers=A
    )
    job = finished_job(client, resp.json()["job_id"], source="model")
    assert job["result"]["v"] == 2
    v2 = client.get(f"/projects/{pid}/designs/2", headers=A).json()["plan_json"]
    types = sorted(r["type"] for f in v2["floors"] for r in f["rooms"])
    assert types.count("study") == 1
    assert (
        types.count("bedroom")
        == sorted(r["type"] for r in v1["floors"][0]["rooms"]).count("bedroom") - 1
    )
