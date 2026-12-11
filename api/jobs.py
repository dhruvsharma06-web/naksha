"""Job pattern: long calls return 202 {job_id}; status goes out on WebSocket topic job/{job_id}.

Stage 1 runs jobs in the API process as background tasks. Step Functions replaces the runner
in a later stage; the status shape and the topic stay the same.
"""

from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import Callable
from typing import Any

from api.errors import ApiError, error_body
from api.store import TERMINAL, Job

log = logging.getLogger("naksha.jobs")

QUEUE_SIZE = 100


def topic(job_id: str) -> str:
    return f"job/{job_id}"


def stub_delay_s() -> float:
    """Pause in ``running`` so clients can see the transition. Tests set it to 0."""
    try:
        value = float(os.environ.get("NAKSHA_STUB_JOB_DELAY_S", "0.5"))
    except ValueError:
        return 0.5
    return min(max(value, 0.0), 10.0)


class JobHub:
    """Fans job status out to WebSocket connections that subscribed to its topic."""

    def __init__(self) -> None:
        self._subscribers: dict[str, set[asyncio.Queue[dict[str, Any]]]] = {}

    def subscribe(self, job_id: str, queue: asyncio.Queue[dict[str, Any]]) -> None:
        self._subscribers.setdefault(job_id, set()).add(queue)

    def unsubscribe(self, job_id: str, queue: asyncio.Queue[dict[str, Any]]) -> None:
        queues = self._subscribers.get(job_id)
        if queues is not None:
            queues.discard(queue)
            if not queues:
                del self._subscribers[job_id]

    def subscriber_count(self, job_id: str) -> int:
        return len(self._subscribers.get(job_id, ()))

    def publish(self, job: Job) -> None:
        message = {"topic": topic(job.id), "data": job.view()}
        for queue in list(self._subscribers.get(job.id, ())):
            try:
                queue.put_nowait(message)
            except asyncio.QueueFull:
                # A slow client misses an update; GET /jobs/{job_id} still has the status.
                # The final status always gets through: it replaces the oldest queued message.
                log.warning("subscriber queue full for %s", topic(job.id))
                if job.status in TERMINAL:
                    queue.get_nowait()
                    queue.put_nowait(message)


async def run_job(
    hub: JobHub, job: Job, work: Callable[[], dict[str, Any]], delay_s: float = 0.0
) -> None:
    """Run ``work`` in a worker thread and record its result or error, publishing each change."""
    job.status = "running"
    hub.publish(job)
    try:
        if delay_s:
            await asyncio.sleep(delay_s)
        job.result = await asyncio.to_thread(work)
        job.status = "done"
    except asyncio.CancelledError:
        job.error = error_body("cancelled", "the server stopped before the job finished", True)
        job.status = "error"
        hub.publish(job)
        raise
    except ApiError as exc:
        job.error = exc.body()
        job.status = "error"
    except Exception:
        log.exception("job %s (%s) failed", job.id, job.kind)
        job.error = error_body("internal", "the job failed unexpectedly", True)
        job.status = "error"
    hub.publish(job)
