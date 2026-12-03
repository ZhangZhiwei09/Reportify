"""Run queueing (M13).

The API persists a ``queued`` run and hands it to an arq worker. ``RunRequest`` is
a frozen dataclass of UUIDs, so it is serialised explicitly rather than pickled —
the payload stays readable and stable across deployments.
"""

from __future__ import annotations

import logging
import time
from typing import Any, cast
from uuid import UUID

from arq import create_pool
from arq.connections import ArqRedis, RedisSettings

from reportify.modules.runtime.schemas import RunRequest, Trigger

logger = logging.getLogger(__name__)

JOB_NAME = "run_task"
RESUME_JOB_NAME = "resume_run"


def run_request_payload(request: RunRequest) -> dict[str, Any]:
    return {
        "conversation_id": str(request.conversation_id),
        "task_id": str(request.task_id),
        "user_message_id": str(request.user_message_id),
        "trigger": request.trigger,
        "skill_names": list(request.skill_names),
        "template_name": request.template_name,
        "model_overrides": dict(request.model_overrides),
        "idempotency_key": request.idempotency_key,
        "schedule_id": str(request.schedule_id) if request.schedule_id else None,
    }


def run_request_from_payload(payload: dict[str, Any]) -> RunRequest:
    schedule_id = payload.get("schedule_id")
    return RunRequest(
        conversation_id=UUID(payload["conversation_id"]),
        task_id=UUID(payload["task_id"]),
        user_message_id=UUID(payload["user_message_id"]),
        trigger=cast(Trigger, payload.get("trigger") or "interactive"),
        skill_names=tuple(payload.get("skill_names") or ()),
        template_name=payload.get("template_name"),
        model_overrides=dict(payload.get("model_overrides") or {}),
        idempotency_key=payload.get("idempotency_key"),
        schedule_id=UUID(schedule_id) if schedule_id else None,
    )


async def create_queue_pool(redis_dsn: str) -> ArqRedis:
    return await create_pool(RedisSettings.from_dsn(redis_dsn))


class QueueLauncher:
    """``AgentRuntime`` launcher that enqueues instead of spawning a task."""

    def __init__(
        self,
        pool: ArqRedis,
        *,
        queue_name: str = "reportify",
    ) -> None:
        self._pool = pool
        self._queue_name = queue_name

    async def __call__(self, run_id: UUID, request: RunRequest) -> None:
        job = await self._pool.enqueue_job(
            JOB_NAME,
            str(run_id),
            run_request_payload(request),
            _job_id=f"run:{run_id}",
            _queue_name=self._queue_name,
        )
        if job is None:
            # The same run id can only be re-enqueued after a retry; the job id
            # is what makes that a no-op instead of a duplicate execution.
            logger.warning(
                "job already exists for run",
                extra={"run_id": str(run_id)},
            )

    async def resume(self, run_id: UUID) -> None:
        """Ask the worker to continue a parked run (M16)."""
        job = await self._pool.enqueue_job(
            RESUME_JOB_NAME,
            str(run_id),
            _job_id=f"resume:{run_id}:{time.time_ns()}",
            _queue_name=self._queue_name,
        )
        if job is None:
            logger.warning(
                "resume job was not enqueued",
                extra={"run_id": str(run_id)},
            )
