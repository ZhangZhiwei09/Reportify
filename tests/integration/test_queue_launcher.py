from __future__ import annotations

import os
from uuid import uuid4

import pytest
from arq.jobs import Job, JobStatus

from reportify.bootstrap import build_services, close_services
from reportify.core.queue import QueueLauncher, create_queue_pool, run_request_payload
from reportify.db.repositories import conversations as conversations_repo
from reportify.db.repositories import tasks as tasks_repo
from reportify.modules.runtime.schemas import RunRequest
from reportify.workers.bootstrap import run_task
from tests.support import scripted_model, text_step

REDIS_URL = os.getenv("REPORTIFY_TEST_REDIS_URL")

pytestmark = pytest.mark.skipif(
    not REDIS_URL,
    reason="REPORTIFY_TEST_REDIS_URL is not set",
)


async def test_api_enqueues_and_worker_executes_the_queued_run(
    settings,
    session_factory,
) -> None:
    assert REDIS_URL is not None
    queue_name = f"reportify-test-{uuid4().hex[:8]}"
    pool = await create_queue_pool(REDIS_URL)
    services = await build_services(
        settings,
        model=scripted_model([text_step("完成。")]),
        launcher=QueueLauncher(pool, queue_name=queue_name),
    )
    try:
        await services.tool_registry.sync_builtins()
        async with session_factory() as session:
            conversation = await conversations_repo.create_conversation(
                session, title="queue"
            )
            task = await tasks_repo.create_task(
                session, conversation_id=conversation.id, goal="排队执行"
            )
            message = await conversations_repo.append_message(
                session,
                conversation.id,
                role="user",
                message_type="user_message",
                content="排队执行",
                task_id=task.id,
            )
        request = RunRequest(
            conversation_id=conversation.id,
            task_id=task.id,
            user_message_id=message.id,
        )

        run_id = await services.runtime.start(request)

        # The API did not execute locally; the job is waiting for the worker.
        assert run_id not in services.runtime._tasks  # noqa: SLF001
        job = Job(
            f"run:{run_id}",
            pool,
            _queue_name=queue_name,
        )
        assert await job.status() == JobStatus.queued

        status = await run_task(
            {"services": services},
            str(run_id),
            run_request_payload(request),
        )
        assert status == "succeeded"

        run = await services.runtime.get_run(run_id)
        assert run.status == "succeeded"
        # The job itself is still queued in Redis: this test executed the worker
        # function directly instead of starting a real arq consumer.
        assert await job.status() == JobStatus.queued
    finally:
        await pool.aclose()
        await close_services(services)
