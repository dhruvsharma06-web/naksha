"""In-memory project store backed by the sample fixtures (Stage 1).

Everything here lives in process memory and is lost on restart. Aurora replaces it in a later
stage. Its ``data_source`` is ``"fixture"`` and the API puts that in the
``X-Naksha-Data-Source`` header of every contract response, so sample data is never mistaken
for real output.

Ownership: every lookup takes the caller's user id. A project or job that belongs to someone
else answers 404, exactly like one that does not exist, so ids cannot be probed.
"""

from __future__ import annotations

import copy
import json
import secrets
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from agents.common.plan_validator import validate_plan
from api.errors import ApiError, not_found

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"

# Caps that keep one user from exhausting the memory of a dev server.
MAX_PROJECTS_PER_USER = 100
MAX_DESIGNS_PER_PROJECT = 50
MAX_JOBS_PER_USER = 1000
MAX_PHOTOS_PER_PROJECT = 500
MAX_PHOTOS_PER_USER = 2000  # all projects together: bounds what one account can store
UPLOAD_URL_TTL_S = 15 * 60

TERMINAL = frozenset({"done", "error"})


def _load(root: Path, name: str) -> Any:
    with (root / name).open(encoding="utf-8") as f:
        return json.load(f)


@dataclass(frozen=True)
class Fixtures:
    plans: dict[str, dict[str, Any]]
    findings: list[dict[str, Any]]
    deviations: list[dict[str, Any]]
    boq: list[dict[str, Any]]
    care: dict[str, Any]

    @classmethod
    def load(cls, root: Path = FIXTURES) -> Fixtures:
        return cls(
            plans={
                "2bhk": _load(root, "plan_2bhk.json"),
                "g1_villa": _load(root, "plan_g1_villa.json"),
            },
            findings=_load(root, "api/findings_sample.json"),
            deviations=_load(root, "api/deviation_sample.json"),
            boq=_load(root, "api/boq_sample.json"),
            care=_load(root, "care_sample.json"),
        )


def new_id(prefix: str) -> str:
    """An unguessable id, e.g. ``prj_3f9c...`` (128 random bits)."""
    return f"{prefix}_{secrets.token_hex(16)}"


def plan_element_ids(plan: dict[str, Any]) -> set[str]:
    ids: set[str] = set()
    for floor in plan.get("floors", []):
        for kind in ("rooms", "walls", "openings", "columns"):
            ids.update(e["id"] for e in floor.get(kind, []))
    return ids


@dataclass
class Project:
    id: str
    owner: str
    plot: dict[str, Any] | None = None
    designs: dict[int, dict[str, Any]] = field(default_factory=dict)
    design_sources: dict[int, str] = field(default_factory=dict)  # "fixture" or "model"
    photo_count: int = 0
    pending_brief: str | None = None  # a brief waiting for answers to follow-up questions

    def latest_version(self) -> int:
        return max(self.designs, default=0)


@dataclass
class Job:
    id: str
    owner: str
    project_id: str
    kind: str
    status: str = "queued"
    result: dict[str, Any] | None = None
    error: dict[str, Any] | None = None

    def view(self) -> dict[str, Any]:
        """The JobStatus shape from the contract."""
        out: dict[str, Any] = {"status": self.status}
        if self.status == "done":
            out["result"] = self.result
        if self.status == "error":
            out["error"] = self.error
        return out


@dataclass
class Negotiation:
    id: str
    owner: str
    project_id: str


@dataclass
class PhotoUpload:
    id: str
    project_id: str
    owner: str
    signature: str
    expires_at: float
    received_bytes: int | None = None  # stub uploads only
    s3_key: str | None = None  # S3 uploads only


DESIGN_SOURCES = frozenset({"fixture", "model"})


class Store:
    # Where everything except designs comes from (findings, BOQ, care tasks...): samples.
    data_source = "fixture"

    def __init__(self, fixtures: Fixtures | None = None) -> None:
        self.fixtures = fixtures or Fixtures.load()
        self.projects: dict[str, Project] = {}
        self.jobs: dict[str, Job] = {}
        self.photos: dict[str, PhotoUpload] = {}
        self.negotiations: dict[str, Negotiation] = {}  # none until the cost agent exists
        # Job work runs in worker threads; this keeps version numbers from colliding.
        self._lock = threading.Lock()

    # Projects -------------------------------------------------------------

    def create_project(self, owner: str) -> Project:
        if sum(p.owner == owner for p in self.projects.values()) >= MAX_PROJECTS_PER_USER:
            raise ApiError(429, "limit_reached", "too many projects for this user")
        project = Project(id=new_id("prj"), owner=owner)
        self.projects[project.id] = project
        return project

    def project(self, owner: str, project_id: str) -> Project:
        project = self.projects.get(project_id)
        if project is None or project.owner != owner:
            raise not_found("project")
        return project

    def design(self, owner: str, project_id: str, v: int) -> dict[str, Any]:
        plan = self.project(owner, project_id).designs.get(v)
        if plan is None:
            raise not_found("design version")
        return plan

    def design_source(self, owner: str, project_id: str, v: int) -> str:
        """Where design version ``v`` came from: ``fixture`` or ``model``."""
        self.design(owner, project_id, v)
        return self.project(owner, project_id).design_sources[v]

    def add_design(self, project: Project, plan: dict[str, Any], data_source: str) -> int:
        """Store a new immutable version with its source. Every write is validated first."""
        if data_source not in DESIGN_SOURCES:
            raise ValueError(f"unknown design source {data_source!r}")
        if len(project.designs) >= MAX_DESIGNS_PER_PROJECT:
            raise ApiError(429, "limit_reached", "too many design versions for this project")
        result = validate_plan(plan)
        if not result.ok:
            codes = ", ".join(sorted(result.codes()))
            raise ApiError(422, "invalid_plan", f"plan failed validation: {codes}")
        stored = copy.deepcopy(plan)
        with self._lock:
            if len(project.designs) >= MAX_DESIGNS_PER_PROJECT:
                raise ApiError(429, "limit_reached", "too many design versions for this project")
            v = project.latest_version() + 1
            project.designs[v] = stored
            project.design_sources[v] = data_source
        return v

    def latest_design(self, project: Project) -> dict[str, Any] | None:
        return project.designs.get(project.latest_version())

    def findings_for(self, plan: dict[str, Any]) -> list[dict[str, Any]]:
        """Sample findings whose elements all exist in this plan."""
        ids = plan_element_ids(plan)
        return [copy.deepcopy(f) for f in self.fixtures.findings if set(f["element_ids"]) <= ids]

    # Jobs -----------------------------------------------------------------

    def create_job(self, owner: str, project_id: str, kind: str) -> Job:
        mine = [j for j in self.jobs.values() if j.owner == owner]
        if len(mine) >= MAX_JOBS_PER_USER:
            # Forget the oldest finished jobs first; only unfinished jobs hold the cap.
            for old in mine[: len(mine) - MAX_JOBS_PER_USER + 1]:
                if old.status in TERMINAL:
                    del self.jobs[old.id]
            if sum(j.owner == owner for j in self.jobs.values()) >= MAX_JOBS_PER_USER:
                raise ApiError(429, "limit_reached", "too many unfinished jobs", retryable=True)
        job = Job(id=new_id("job"), owner=owner, project_id=project_id, kind=kind)
        self.jobs[job.id] = job
        return job

    def active_jobs(self, owner: str | None, kind: str) -> int:
        """Unfinished jobs of ``kind`` for ``owner``, or for everyone when owner is None."""
        return sum(
            (owner is None or j.owner == owner) and j.kind == kind and j.status not in TERMINAL
            for j in self.jobs.values()
        )

    def job(self, owner: str, job_id: str) -> Job:
        job = self.jobs.get(job_id)
        if job is None or job.owner != owner:
            raise not_found("job")
        return job

    def negotiation(self, owner: str, negotiation_id: str) -> Negotiation:
        negotiation = self.negotiations.get(negotiation_id)
        if negotiation is None or negotiation.owner != owner:
            raise not_found("negotiation")
        return negotiation

    # Photos ---------------------------------------------------------------

    def create_photo_upload(self, project: Project) -> PhotoUpload:
        if project.photo_count >= MAX_PHOTOS_PER_PROJECT:
            raise ApiError(429, "limit_reached", "too many photos for this project")
        mine = sum(p.photo_count for p in self.projects.values() if p.owner == project.owner)
        if mine >= MAX_PHOTOS_PER_USER:
            raise ApiError(429, "limit_reached", "too many photos for this account")
        photo = PhotoUpload(
            id=new_id("pho"),
            project_id=project.id,
            owner=project.owner,
            signature=secrets.token_urlsafe(32),
            expires_at=time.monotonic() + UPLOAD_URL_TTL_S,
        )
        project.photo_count += 1
        self.photos[photo.id] = photo
        return photo

    def forget_photo_upload(self, project: Project, photo: PhotoUpload) -> None:
        """Undo ``create_photo_upload`` when no URL could be made for it."""
        if self.photos.pop(photo.id, None) is not None:
            project.photo_count -= 1

    def photo_for_upload(self, photo_id: str, signature: str) -> PhotoUpload:
        """The upload a signed URL points at, or ApiError(403) for any mismatch."""
        photo = self.photos.get(photo_id)
        if (
            photo is None
            or not secrets.compare_digest(photo.signature.encode(), signature.encode())
            or time.monotonic() > photo.expires_at
        ):
            raise ApiError(403, "forbidden", "upload URL is invalid or has expired")
        return photo
