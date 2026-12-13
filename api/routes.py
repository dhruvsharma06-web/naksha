"""Contract endpoints from contracts/openapi.yaml, served from fixtures in Stage 1.

What each endpoint does today:
- Projects, plots, design versions, photos and jobs are real records in the in-memory store.
- A photo upload URL is a presigned S3 PUT when ``NAKSHA_PHOTOS_BUCKET`` is set (api/photos.py),
  otherwise the API's own stub that counts the bytes and stores nothing.
- A brief runs a job that stores a new, validated design version. With ``ORCHESTRATOR_RUNTIME_ARN``
  (AgentCore) or ``ORCHESTRATOR_URL`` (local agent) set, the plan comes from the orchestrator
  agent; otherwise the API picks the fixture itself (a G+1 or villa brief gets the two-floor
  fixture, anything else the 2BHK). An edit stores an unchanged copy (no architect edits yet).
- Findings, care plan, deviations and BOQ are the sample fixtures, limited to items whose
  elements exist in the project's latest design (none before the first design). Their
  citations start with "FIXTURE" so they cannot be read as real rules.
- Quote checking, negotiations and the WhatsApp webhook are not built: they answer honestly
  (job error ``not_implemented``, 404, 501) rather than with invented results.
"""

from __future__ import annotations

import copy
import json
import logging
import math
import os
from typing import Annotated, Any, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, Path, Request, Response
from pydantic import BaseModel, ConfigDict, Field, Strict, field_validator, model_validator
from shapely.geometry import Polygon

from agents.architect.facts import (
    MAX_ANSWER_CHARS,
    MAX_QUESTIONS,
    QUESTION_IDS,
    brief_with_answers,
    questions_for,
)
from agents.common.fixture_plans import fixture_key_for_brief
from api.agent_client import AgentCallError, AgentClient, AgentCoreClient, LocalAgentClient
from api.auth import current_user
from api.errors import ApiError, not_found, not_implemented
from api.jobs import JobHub, run_job, stub_delay_s
from api.photos import photo_key, photos_bucket, presigned_put
from api.store import Project, Store, plan_element_ids

log = logging.getLogger("naksha.routes")

router = APIRouter()

MAX_PHOTO_BYTES = 10 * 1024 * 1024
MAX_ACTIVE_BRIEFS = 3  # per user; each brief may start a paid model call
MAX_ACTIVE_BRIEFS_TOTAL = 10  # all users together: bounds model spend and AgentCore sessions
BACKSLASH = chr(92)


def get_orchestrator_client() -> AgentClient | None:
    """The orchestrator agent to call, or None to use fixtures directly."""
    arn = os.environ.get("ORCHESTRATOR_RUNTIME_ARN", "").strip()
    if arn:
        return AgentCoreClient.from_env(arn, os.environ.get("AWS_REGION", "ap-south-1"))
    url = os.environ.get("ORCHESTRATOR_URL", "").strip()
    return LocalAgentClient(url) if url else None


# Tests replace this to run without an agent.
orchestrator_client_provider = get_orchestrator_client


# Agent error codes passed on to users, with our own wording (agent text is only logged).
AGENT_ERRORS = {
    "no_design": ("the design agent finished without a design; try again", True),
    "bad_request": ("the design agent could not read the request", False),
    # F1.5 edits
    "design_failed": ("the design agent could not make a valid plan; try again", True),
    "edit_unavailable": ("design edits are not available yet", False),
    "not_editable": ("this design cannot be edited automatically", False),
    "bad_base": ("the design to edit is not a valid plan", False),
}
DESIGN_JOB_KINDS = ("brief", "edit")  # both may start a paid model call
MAX_PLAN_JSON_BYTES = 1024 * 1024
# "fixture": a sample plan (no model configured); "model": laid out by the Architect's model
# from the brief (S2.1). Either way the plan is validated again before it is stored.
ACCEPTED_DATA_SOURCES = frozenset({"fixture", "model"})


def check_design_capacity(store: Store, user: str) -> None:
    """Refuse a new brief or edit while too many paid design calls are running."""
    mine = sum(store.active_jobs(user, kind) for kind in DESIGN_JOB_KINDS)
    if mine >= MAX_ACTIVE_BRIEFS:
        raise ApiError(429, "limit_reached", "wait for your running designs to finish", True)
    if sum(store.active_jobs(None, kind) for kind in DESIGN_JOB_KINDS) >= MAX_ACTIVE_BRIEFS_TOTAL:
        raise ApiError(503, "busy", "too many designs are running; try again in a minute", True)


def plan_from_orchestrator(
    client: AgentClient, brief: str | None = None, edit: dict[str, Any] | None = None
) -> tuple[dict[str, Any], str]:
    """Ask the orchestrator for a plan from a brief, or for an edited plan (F1.5).

    Its reply is untrusted until add_design validates it.
    """
    payload = {"edit": edit} if edit is not None else {"brief": brief}
    try:
        out = client.invoke(payload)
    except AgentCallError as exc:
        log.warning("design agent call failed: %s", exc)
        raise ApiError(
            502, "agent_unavailable", "the design agent could not be reached", True
        ) from exc
    if "error" in out:
        log.warning("design agent error: %.500r", out["error"])
        err = out["error"] if isinstance(out["error"], dict) else {}
        code = err.get("code")
        message, retryable = AGENT_ERRORS.get(code, ("the design agent failed", True))
        raise ApiError(502, code if code in AGENT_ERRORS else "agent_error", message, retryable)
    plan, source = out.get("plan_json"), out.get("data_source")
    if not isinstance(plan, dict) or source not in ACCEPTED_DATA_SOURCES:
        raise ApiError(502, "bad_agent_reply", "the design agent returned no usable plan", True)
    if len(json.dumps(plan)) > MAX_PLAN_JSON_BYTES:  # bounds the validation work
        raise ApiError(502, "bad_agent_reply", "the design agent returned an oversized plan", True)
    return plan, source


def get_store(request: Request) -> Store:
    return request.app.state.store


def get_hub(request: Request) -> JobHub:
    return request.app.state.hub


User = Annotated[str, Depends(current_user)]
StoreDep = Annotated[Store, Depends(get_store)]
HubDep = Annotated[JobHub, Depends(get_hub)]
Version = Annotated[int, Path(ge=1, le=1_000_000)]


# Request bodies ---------------------------------------------------------------


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class BriefIn(_Strict):
    text: str | None = Field(default=None, min_length=1, max_length=4000)
    audio_s3_key: str | None = Field(default=None, min_length=1, max_length=1024)
    # CR-20: answers to the follow-up questions of this project's waiting brief.
    answers: dict[str, str] | None = Field(default=None, min_length=1, max_length=MAX_QUESTIONS)

    @model_validator(mode="before")
    @classmethod
    def _no_nulls(cls, data: Any) -> Any:
        if isinstance(data, dict):
            for key in ("text", "audio_s3_key", "answers"):
                if key in data and data[key] is None:
                    raise ValueError(f"{key} must be given as a value, not null")
        return data

    @field_validator("answers")
    @classmethod
    def _known_answers(cls, answers: dict[str, str] | None) -> dict[str, str] | None:
        if answers is None:
            return None
        for qid, answer in answers.items():
            if qid not in QUESTION_IDS:
                raise ValueError(f"unknown question id {qid[:40]!r}")
            if not 1 <= len(answer) <= MAX_ANSWER_CHARS or not answer.strip():
                raise ValueError(f"answers must be 1..{MAX_ANSWER_CHARS} characters")
        return answers

    @model_validator(mode="after")
    def _text_or_audio(self) -> BriefIn:
        if self.text is None and self.audio_s3_key is None and self.answers is None:
            raise ValueError("give text, audio_s3_key or answers")
        return self


class EditIn(_Strict):
    text: str = Field(min_length=1, max_length=4000)


class QuoteIn(_Strict):
    s3_key: str = Field(min_length=1, max_length=1024)


# Strict: JSON numbers only, no numeric strings such as "77.1".
Position = Annotated[list[Annotated[float, Strict()]], Field(min_length=2, max_length=3)]
Ring = Annotated[list[Position], Field(min_length=4, max_length=64)]


class PolygonGeoJSON(BaseModel):
    """A GeoJSON Polygon (RFC 7946): closed rings of [lon, lat] positions, outer ring first."""

    type: Literal["Polygon"]
    coordinates: Annotated[list[Ring], Field(min_length=1, max_length=10)]

    @field_validator("coordinates")
    @classmethod
    def _valid_polygon(cls, rings: list[list[list[float]]]) -> list[list[list[float]]]:
        for ring in rings:
            for lon, lat, *_ in ring:
                if not (math.isfinite(lon) and math.isfinite(lat)):
                    raise ValueError("coordinates must be finite numbers")
                if not (-180 <= lon <= 180 and -90 <= lat <= 90):
                    raise ValueError("coordinates must be [longitude, latitude] in degrees")
            if ring[0][:2] != ring[-1][:2]:
                raise ValueError("each ring must be closed (first position == last)")
        shell, *holes = ([tuple(p[:2]) for p in ring] for ring in rings)
        polygon = Polygon(shell, holes)
        if not polygon.is_valid or polygon.area <= 0:
            raise ValueError("polygon is self-intersecting or has no area")
        return rings


class PlotIn(_Strict):
    polygon_geojson: PolygonGeoJSON
    facing: str = Field(min_length=1, max_length=32)
    road_sides: Annotated[
        list[Annotated[str, Field(min_length=1, max_length=32)]], Field(max_length=8)
    ]


def check_project_key(project: Project, key: str) -> None:
    """A client-supplied S3 key must point inside this project's own prefix (CR-2)."""
    prefix = f"projects/{project.id}/"
    rest = key.removeprefix(prefix)
    bad_part = any(part in ("", ".", "..") for part in rest.split("/"))
    if rest == key or not rest or bad_part or BACKSLASH in key:
        raise ApiError(422, "validation_error", f"S3 key must be under {prefix}")


def latest_element_ids(store: Store, project: Project) -> set[str] | None:
    """Element ids of the latest design, or None before the first design."""
    plan = store.latest_design(project)
    return None if plan is None else plan_element_ids(plan)


# Projects and design ------------------------------------------------------------


@router.post("/projects")
async def create_project(user: User, store: StoreDep) -> dict[str, str]:
    return {"project_id": store.create_project(user).id}


@router.post("/projects/{project_id}/brief", status_code=202)
async def submit_brief(
    project_id: str,
    body: BriefIn,
    user: User,
    store: StoreDep,
    hub: HubDep,
    background: BackgroundTasks,
) -> dict[str, str]:
    project = store.project(user, project_id)
    if body.audio_s3_key is not None:
        check_project_key(project, body.audio_s3_key)
    try:
        client = orchestrator_client_provider()
    except ValueError as exc:  # e.g. a non-localhost ORCHESTRATOR_URL
        raise ApiError(500, "misconfigured", "the design agent is misconfigured") from exc
    if client is not None and body.text is None and body.answers is None:
        raise not_implemented("voice briefs with the design agent")
    check_design_capacity(store, user)
    # CR-20: the brief is settled here, at submit time, so two requests on one project can
    # never both use (or clear) the same waiting brief.
    questions = []
    if body.answers is None:
        brief = body.text
        if brief is not None:
            questions = questions_for(brief)
        project.pending_brief = brief if questions else None
    else:
        base = body.text if body.text is not None else project.pending_brief
        if base is None:
            raise ApiError(409, "no_pending_brief", "there is no brief waiting for answers")
        brief = brief_with_answers(base, body.answers)
        project.pending_brief = None
    job = store.create_job(user, project.id, "brief")

    def work() -> dict[str, Any]:
        if questions:  # ask first; no model is called before the answers are in
            return {
                "project_id": project.id,
                "questions": [{"id": q.id, "text": q.text} for q in questions],
            }
        if client is None:
            plan, source = store.fixtures.plans[fixture_key_for_brief(brief)], store.data_source
        else:
            plan, source = plan_from_orchestrator(client, brief or "")
        v = store.add_design(project, plan, source)
        return {"project_id": project.id, "v": v, "data_source": source}

    background.add_task(run_job, hub, job, work, stub_delay_s())
    return {"job_id": job.id}


@router.get("/projects/{project_id}/designs/{v}")
async def get_design(
    project_id: str, v: Version, user: User, store: StoreDep, request: Request
) -> dict[str, Any]:
    plan = store.design(user, project_id, v)
    # The plan and the (sample) findings can come from different places; the header says both.
    request.state.data_sources = {store.design_source(user, project_id, v), store.data_source}
    return {"plan_json": copy.deepcopy(plan), "glb_url": None, "findings": store.findings_for(plan)}


@router.post("/projects/{project_id}/designs/{v}/edit", status_code=202)
async def edit_design(
    project_id: str,
    v: Version,
    body: EditIn,
    user: User,
    store: StoreDep,
    hub: HubDep,
    background: BackgroundTasks,
) -> dict[str, str]:
    project = store.project(user, project_id)
    base = store.design(user, project_id, v)
    base_source = store.design_source(user, project_id, v)
    try:
        client = orchestrator_client_provider()
    except ValueError as exc:  # e.g. a non-localhost ORCHESTRATOR_URL
        raise ApiError(500, "misconfigured", "the design agent is misconfigured") from exc
    check_design_capacity(store, user)
    job = store.create_job(user, project.id, "edit")

    def work() -> dict[str, Any]:
        if client is None:
            # Local development without an agent: the new version is an unchanged copy of the
            # base version, so it keeps the base version's source (never labelled "model").
            new_v = store.add_design(project, base, base_source)
            return {"project_id": project.id, "v": new_v, "data_source": base_source}
        # F1.5: the Architect changes the base plan as asked; the result is validated again.
        plan, source = plan_from_orchestrator(
            client, edit={"plan_json": base, "instruction": body.text}
        )
        new_v = store.add_design(project, plan, source)
        return {"project_id": project.id, "v": new_v, "data_source": source}

    background.add_task(run_job, hub, job, work, stub_delay_s())
    return {"job_id": job.id}


@router.get("/projects/{project_id}/designs/{v}/findings")
async def list_findings(
    project_id: str, v: Version, user: User, store: StoreDep
) -> list[dict[str, Any]]:
    return store.findings_for(store.design(user, project_id, v))


# Site --------------------------------------------------------------------------


@router.post("/projects/{project_id}/plot", status_code=204)
async def save_plot(project_id: str, body: PlotIn, user: User, store: StoreDep) -> Response:
    store.project(user, project_id).plot = body.model_dump()
    return Response(status_code=204)


@router.get("/projects/{project_id}/care")
async def get_care_plan(project_id: str, user: User, store: StoreDep) -> dict[str, Any]:
    ids = latest_element_ids(store, store.project(user, project_id))
    if ids is None:
        return {"stages": [], "care_tasks": []}
    care = copy.deepcopy(store.fixtures.care)
    care["care_tasks"] = [t for t in care["care_tasks"] if t["element_id"] in ids]
    return care


@router.post("/projects/{project_id}/photos")
async def create_photo_upload(
    project_id: str, request: Request, user: User, store: StoreDep
) -> dict[str, str]:
    project = store.project(user, project_id)
    try:
        bucket = photos_bucket()
    except ValueError as exc:
        raise ApiError(500, "misconfigured", "photo storage is misconfigured") from exc
    photo = store.create_photo_upload(project)
    if bucket is not None:
        try:
            key = photo_key(project.id, photo.id)
            url = presigned_put(bucket, key)
        except Exception as exc:  # e.g. no AWS credentials: the URL could not be signed
            store.forget_photo_upload(project, photo)
            log.exception("could not sign a photo upload URL")
            raise ApiError(503, "unavailable", "photo upload is unavailable", True) from exc
        photo.s3_key = key
        return {"upload_url": url, "photo_id": photo.id}
    url = request.url_for("stub_upload", photo_id=photo.id).include_query_params(
        sig=photo.signature
    )
    base = os.environ.get("NAKSHA_PUBLIC_BASE_URL", "").strip().rstrip("/")
    if base:  # do not trust the Host header behind a proxy
        return {"upload_url": f"{base}{url.path}?{url.query}", "photo_id": photo.id}
    return {"upload_url": str(url), "photo_id": photo.id}


@router.put("/internal/stub/uploads/{photo_id}", include_in_schema=False, name="stub_upload")
async def stub_upload(photo_id: str, request: Request, store: StoreDep, sig: str = "") -> Response:
    """Stands in for the presigned S3 PUT. The signature in the URL is the credential.

    The bytes are counted and thrown away: nothing is stored or analysed. Off when photos go
    to S3, so there is never a second way in.
    """
    try:
        if photos_bucket() is not None:
            raise not_found("upload")
    except ValueError as exc:
        raise not_found("upload") from exc
    photo = store.photo_for_upload(photo_id, sig)
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > MAX_PHOTO_BYTES:
        raise ApiError(413, "too_large", "photo is larger than 10 MB")
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > MAX_PHOTO_BYTES:
            raise ApiError(413, "too_large", "photo is larger than 10 MB")
    if size == 0:
        raise ApiError(400, "empty_upload", "the upload has no body")
    photo.received_bytes = size
    return Response(status_code=200)


@router.get("/projects/{project_id}/deviations")
async def list_deviations(project_id: str, user: User, store: StoreDep) -> list[dict[str, Any]]:
    ids = latest_element_ids(store, store.project(user, project_id))
    if ids is None:
        return []
    return [copy.deepcopy(d) for d in store.fixtures.deviations if d["element_id"] in ids]


# Cost --------------------------------------------------------------------------


@router.get("/projects/{project_id}/boq")
async def get_boq(project_id: str, user: User, store: StoreDep) -> list[dict[str, Any]]:
    if latest_element_ids(store, store.project(user, project_id)) is None:
        return []
    return copy.deepcopy(store.fixtures.boq)


@router.post("/projects/{project_id}/quotes", status_code=202)
async def submit_quote(
    project_id: str,
    body: QuoteIn,
    user: User,
    store: StoreDep,
    hub: HubDep,
    background: BackgroundTasks,
) -> dict[str, str]:
    project = store.project(user, project_id)
    check_project_key(project, body.s3_key)
    job = store.create_job(user, project.id, "quote")

    def work() -> dict[str, Any]:
        raise not_implemented("quote checking")

    background.add_task(run_job, hub, job, work, stub_delay_s())
    return {"job_id": job.id}


@router.post("/negotiations/{negotiation_id}/approve")
async def approve_negotiation(negotiation_id: str, user: User, store: StoreDep) -> dict[str, bool]:
    # Nothing is ever sent from here without an approval record (request_owner_approval);
    # until the cost agent creates negotiations there is nothing to approve.
    store.negotiation(user, negotiation_id)
    raise not_implemented("negotiation approval")


@router.post("/webhooks/whatsapp")
async def whatsapp_webhook() -> Response:
    # Unauthenticated by design, so it must verify the sender before reading anything.
    # Verification is not built yet, so every event is refused unread.
    raise ApiError(501, "not_implemented", "webhook sender verification is not configured")


# Jobs --------------------------------------------------------------------------


@router.get("/jobs/{job_id}")
async def get_job(job_id: str, user: User, store: StoreDep, request: Request) -> dict[str, Any]:
    view = store.job(user, job_id).view()
    result = view.get("result")
    if isinstance(result, dict) and result.get("data_source") in ACCEPTED_DATA_SOURCES:
        request.state.data_sources = {result["data_source"]}
    return view
