"""Two real arq consumers, one queue, eight runs (M21).

``test_queue_launcher`` calls ``run_task`` directly, so it never exercises a
worker loop. Here two ``arq.worker.Worker`` instances boot at the same time
(each builds its own service graph), drain one queue and must finish every run
exactly once — the multi-worker contract the compose file implies.
"""

from __future__ import annotations

import asyncio
import os
import signal
import time
from uuid import UUID, uuid4

import pytest
from arq.connections import RedisSettings
from arq.worker import Worker
from pydantic_ai.messages import ModelResponse, TextPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from sqlalchemy import text

from reportify.bootstrap import build_services, close_services
from reportify.core.queue import QueueLauncher, create_queue_pool
from reportify.db.repositories import conversations as conversations_repo
from reportify.db.repositories import tasks as tasks_repo
from reportify.modules.runtime.schemas import RunRequest
from reportify.workers.bootstrap import run_task, shutdown, startup
from tests.support import TERMINAL_RUN_STATUSES, scripted_model

REDIS_URL = os.getenv("REPORTIFY_TEST_REDIS_URL")

pytestmark = pytest.mark.skipif(
    not REDIS_URL,
    reason="REPORTIFY_TEST_REDIS_URL is not set",
)

RUNS = 8
WORKERS = 2
MODEL_DELAY = 0.3


def _slow_model(starts: list[float]) -> FunctionModel:
    """A model that takes long enough for the two workers to overlap."""

    async def _function(messages, info: AgentInfo) -> ModelResponse:
        starts.append(time.monotonic())
        await asyncio.sleep(MODEL_DELAY)
        return ModelResponse(parts=[TextPart(content="完成。")])

    async def _stream(messages, info: AgentInfo):
        # The runtime streams events, so FunctionModel needs both callables.
        starts.append(time.monotonic())
        await asyncio.sleep(MODEL_DELAY)
        yield "完成。"

    return FunctionModel(_function, stream_function=_stream, model_name="slow-scripted")


async def _seed_run(session_factory, index: int) -> RunRequest:
    async with session_factory() as session:
        conversation = await conversations_repo.create_conversation(session, title=f"load-{index}")
        task = await tasks_repo.create_task(
            session, conversation_id=conversation.id, goal=f"并发任务 {index}"
        )
        message = await conversations_repo.append_message(
            session,
            conversation.id,
            role="user",
            message_type="user_message",
            content=f"并发任务 {index}",
            task_id=task.id,
        )
    return RunRequest(
        conversation_id=conversation.id,
        task_id=task.id,
        user_message_id=message.id,
    )


async def _wait_for_completion(
    session_factory,
    run_ids: list[UUID],
    workers: list[Worker],
    pool,
    queue_name: str,
    *,
    wait_seconds: float = 60.0,
) -> tuple[list[str], int]:
    """Wait for DB state *and* arq bookkeeping: its counters lag the run rows."""
    deadline = time.monotonic() + wait_seconds
    statuses: list[str] = []
    completed = 0
    while time.monotonic() < deadline:
        async with session_factory() as session:
            statuses = [(await tasks_repo.get_run(session, run_id)).status for run_id in run_ids]
        completed = sum(worker.jobs_complete for worker in workers)
        if (
            all(status in TERMINAL_RUN_STATUSES for status in statuses)
            and completed == len(run_ids)
            and await pool.zcard(queue_name) == 0
        ):
            return statuses, completed
        await asyncio.sleep(0.05)
    raise AssertionError(
        f"workers did not finish: statuses={statuses} completed={completed} "
        f"queue={await pool.zcard(queue_name)}"
    )


def _max_overlap(starts: list[float]) -> int:
    return max(
        (sum(1 for start in starts if start <= moment < start + MODEL_DELAY) for moment in starts),
        default=0,
    )


async def test_two_workers_drain_the_queue_exactly_once(
    settings,
    session_factory,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    assert REDIS_URL is not None
    queue_name = f"reportify-load-{uuid4().hex[:8]}"
    starts: list[float] = []
    model = _slow_model(starts)

    # Worker startup builds its own services from the environment; the production
    # path is kept, only the model is swapped for a deterministic one.
    monkeypatch.setenv("REPORTIFY_REPORTS_DIR", str(tmp_path / "reports"))
    monkeypatch.setenv("REPORTIFY_WORKSPACE_DIR", "examples/workspace")
    monkeypatch.setenv("REPORTIFY_REDIS_URL", REDIS_URL)
    monkeypatch.setattr("reportify.bootstrap.build_model", lambda _settings: model)

    pool = await create_queue_pool(REDIS_URL)
    api_services = await build_services(
        settings,
        model=scripted_model([]),
        launcher=QueueLauncher(pool, queue_name=queue_name),
    )
    workers = [
        Worker(
            functions=[run_task],
            on_startup=startup,
            on_shutdown=shutdown,
            redis_settings=RedisSettings.from_dsn(REDIS_URL),
            queue_name=queue_name,
            max_jobs=4,
            poll_delay=0.05,
            job_timeout=60,
            max_tries=1,
            retry_jobs=False,
            handle_signals=False,
            keep_result=5,
        )
        for _ in range(WORKERS)
    ]
    tasks: list[asyncio.Task] = []
    try:
        requests = [await _seed_run(session_factory, index) for index in range(RUNS)]
        run_ids = [await api_services.runtime.start(request) for request in requests]

        # Both consumers boot simultaneously: each runs `sync_builtins`, which
        # used to collide on `uq_tool_definition_name` (M21 fix).
        tasks = [asyncio.create_task(worker.async_run()) for worker in workers]

        statuses, completed = await _wait_for_completion(
            session_factory, run_ids, workers, pool, queue_name
        )

        assert statuses == ["succeeded"] * RUNS
        assert completed == RUNS
        assert len(starts) == RUNS
        assert _max_overlap(starts) >= 2
        assert all(worker.jobs_complete >= 1 for worker in workers), [
            worker.jobs_complete for worker in workers
        ]
        assert await pool.zcard(queue_name) == 0

        async with session_factory() as session:
            rows = (
                await session.execute(
                    text(
                        "SELECT run_id, event_type, count(*) AS total FROM run_event "
                        "WHERE run_id = ANY(:ids) GROUP BY run_id, event_type"
                    ),
                    {"ids": run_ids},
                )
            ).all()
        counts = {(row.run_id, row.event_type): row.total for row in rows}
        for run_id in run_ids:
            assert counts[(run_id, "run_started")] == 1
            assert counts[(run_id, "run_completed")] == 1
    finally:
        # arq's close() raises SIGUSR1 at itself; Windows has no SIGUSR1.
        if not hasattr(signal, "SIGUSR1"):
            monkeypatch.setattr(signal, "SIGUSR1", signal.SIGTERM, raising=False)
        for worker in workers:
            await worker.close()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        await close_services(api_services)
        await pool.aclose()
