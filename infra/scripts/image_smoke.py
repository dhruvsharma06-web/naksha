"""Smoke checks for a running API container (CI `images` job; also runs against a local uvicorn).

Usage:
    python infra/scripts/image_smoke.py deployed <base_url>  # prod mode: all but /health is 401
    python infra/scripts/image_smoke.py local <base_url>     # test mode + dev auth: one brief

Standard library only. Exits non-zero with a message on the first failed check.
"""

from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.request
from typing import Any

BRIEF = "40x60 ft plot, east facing, 2 floors, 3 bedrooms, parking for one car, Pune."


def call(
    method: str, url: str, body: Any = None, token: str | None = None
) -> tuple[int, dict[str, str], Any]:
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, method=method)  # noqa: S310 (fixed http test URL)
    req.add_header("content-type", "application/json")
    if token:
        req.add_header("authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:  # noqa: S310
            raw = resp.read()
            return (
                resp.status,
                {k.lower(): v for k, v in resp.headers.items()},
                json.loads(raw) if raw else None,
            )
    except urllib.error.HTTPError as e:
        raw = e.read()
        return (
            e.code,
            {k.lower(): v for k, v in e.headers.items()},
            json.loads(raw) if raw else None,
        )


def check(ok: bool, what: str) -> None:
    if not ok:
        sys.exit(f"FAIL: {what}")
    print(f"ok   {what}")


def wait_healthy(base: str, seconds: float = 30) -> None:
    deadline = time.monotonic() + seconds
    while True:
        try:
            status, _, body = call("GET", f"{base}/health")
            if status == 200 and body == {"status": "ok"}:
                print("ok   GET /health")
                return
        except OSError:
            pass
        if time.monotonic() > deadline:
            sys.exit("FAIL: /health did not answer 200 in time")
        time.sleep(0.5)


def deployed(base: str) -> None:
    wait_healthy(base)
    status, _, body = call("POST", f"{base}/projects", {}, token="dev-alice")  # noqa: S106 (dev token, must be refused)
    check(status == 401, f"dev token refused in deployed mode (got {status})")
    check(
        isinstance(body, dict) and body.get("error", {}).get("code") == "unauthorized",
        "contract error shape on 401",
    )
    status, _, _ = call("POST", f"{base}/projects", {})
    check(status == 401, f"no token refused (got {status})")
    status, _, _ = call("GET", f"{base}/docs")
    check(status == 404, f"no generated docs (got {status})")


def local(base: str) -> None:
    wait_healthy(base)
    token = "dev-smoke"  # noqa: S105 (local dev token, not a secret)
    status, _, body = call("POST", f"{base}/projects", {}, token=token)
    check(status == 200 and body.get("project_id"), f"POST /projects (got {status} {body})")
    pid = body["project_id"]
    status, _, body = call("POST", f"{base}/projects/{pid}/brief", {"text": BRIEF}, token=token)
    check(status == 202 and body.get("job_id"), f"POST brief -> 202 job (got {status} {body})")
    job = body["job_id"]
    deadline = time.monotonic() + 30
    while True:
        status, _, view = call("GET", f"{base}/jobs/{job}", token=token)
        check(status == 200, f"GET /jobs/{{id}} (got {status})")
        if view["status"] in ("done", "error"):
            break
        if time.monotonic() > deadline:
            sys.exit(f"FAIL: job still {view['status']} after 30 s")
        time.sleep(0.3)
    check(view["status"] == "done", f"brief job done (got {view})")
    check(
        "questions" not in (view.get("result") or {}),
        "a complete brief asks no follow-up questions",
    )
    status, headers, design = call("GET", f"{base}/projects/{pid}/designs/1", token=token)
    check(
        status == 200 and isinstance(design.get("plan_json"), dict), f"GET design v1 (got {status})"
    )
    check(headers.get("x-naksha-data-source") == "fixture", "design labelled as fixture data")


def main() -> None:
    if len(sys.argv) != 3 or sys.argv[1] not in ("deployed", "local"):
        sys.exit(__doc__)
    {"deployed": deployed, "local": local}[sys.argv[1]](sys.argv[2].rstrip("/"))
    print("smoke passed")


if __name__ == "__main__":
    main()
