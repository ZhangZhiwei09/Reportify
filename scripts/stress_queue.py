"""Cross-process queue load harness (M27).

The API process enqueues ``--runs`` real run payloads through ``QueueLauncher``;
``--workers`` child processes each build their own service graph and consume the
same arq queue. The deterministic model sleeps ``--delay`` seconds instead of
calling an LLM, so the harness measures the queue/worker plumbing, not DeepSeek.

Usage (repo root, test database and Redis):

    uv run python -m scripts.stress_queue --workers 3 --runs 24 --delay 0.2

Exits 0 only when every run succeeded, ran exactly once and all workers booted.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import signal
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from uuid import UUID, uuid4

from pydantic_ai.messages import ModelResponse, TextPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from sqlalchemy import text

from reportify.bootstrap import build_services, close_services
from reportify.core.config import Settings
from reportify.core.queue import QueueLauncher, create_queue_pool
from reportify.db.repositories import conversations as conversations_repo
from reportify.db.repositories import tasks as tasks_repo
from reportify.modules.runtime.schemas import RunRequest
from reportify.workers.bootstrap import run_task

TERMINAL = frozenset({"succeeded", "failed", "cancelled", "timed_out"})


# ------------------------------------------------------------------- stats


def percentile(values: Sequence[float], fraction: float) -> float:
    """Nearest-rank percentile (small samples stay honest, no interpolation)."""
    if not values:
        return 0.0
    ordered = sorted(values)
    rank = max(1, min(len(ordered), round(fraction * len(ordered) + 0.4999)))
    return ordered[rank - 1]


def summarize(durations: Sequence[float], *, wall_seconds: float) -> dict[str, float]:
    if not durations:
        return {
            "runs": 0,
            "wall_seconds": round(wall_seconds, 3),
            "throughput_per_second": 0.0,
            "p50_seconds": 0.0,
            "p95_seconds": 0.0,
            "max_seconds": 0.0,
        }
    return {
        "runs": len(durations),
        "wall_seconds": round(wall_seconds, 3),
        "throughput_per_second": round(len(durations) / wall_seconds, 3) if wall_seconds else 0.0,
        "p50_seconds": round(percentile(durations, 0.50), 3),
        "p95_seconds": round(percentile(durations, 0.95), 3),
        "max_seconds": round(max(durations), 3),
    }


# ---------------------------------------------------------------- settings


def _settings(args: argparse.Namespace) -> Settings:
    return Settings(
        _env_file=None,
        database_url=args.database_url,
        redis_url=args.redis_url,
        secret_key="stress-secret",
        workspace_dir=Path("examples/workspace"),
        reports_dir=Path("reports") / "stress",
        scheduler_enabled=False,
        maintenance_enabled=False,
        memory_enabled=False,
        queue_enabled=True,
    )


def _delayed_model(delay: float) -> FunctionModel:
    """Deterministic model: one text answer after ``delay`` seconds."""

    async def _function(messages, info: AgentInfo) -> ModelResponse:
        await asyncio.sleep(delay)
        return ModelResponse(parts=[TextPart(content="完成。")])

    async def _stream(messages, info: AgentInfo):
        await asyncio.sleep(delay)
        yield "完成。"

    return FunctionModel(_function, stream_function=_stream, model_name="stress-scripted")


# ------------------------------------------------------------------ worker


async def _worker_main(args: argparse.Namespace) -> int:
    # arq's close() signals SIGUSR1 at itself; Windows has no SIGUSR1.
    if not hasattr(signal, "SIGUSR1"):
        signal.SIGUSR1 = signal.SIGTERM  # type: ignore[attr-defined]

    import redis.asyncio as redis_async
    from arq.connections import RedisSettings
    from arq.worker import Worker

    settings = _settings(args)
    services = await build_services(settings, model=_delayed_model(args.delay), poll_cancel=True)
    redis_client = redis_async.from_url(args.redis_url, decode_responses=True)
    workers_key = f"stress:workers:{args.queue}"
    stop_key = f"stress:stop:{args.queue}"
    await redis_client.hset(workers_key, str(os.getpid()), "ready")

    worker = Worker(
        functions=[run_task],
        ctx={"services": services},
        redis_settings=RedisSettings.from_dsn(args.redis_url),
        queue_name=args.queue,
        max_jobs=4,
        poll_delay=0.05,
        job_timeout=120,
        max_tries=1,
        retry_jobs=False,
        handle_signals=False,
        keep_result=5,
    )

    async def _watch() -> None:
        while True:
            if await redis_client.get(stop_key):
                await worker.close()
                return
            await asyncio.sleep(0.2)

    watcher = asyncio.create_task(_watch())
    try:
        try:
            await worker.async_run()
        except asyncio.CancelledError:
            pass
        await asyncio.gather(watcher, return_exceptions=True)
    finally:
        await close_services(services)
        await redis_client.aclose()
    print(f"worker {os.getpid()} completed={worker.jobs_complete}", flush=True)
    return 0


# ------------------------------------------------------------------ parent


async def _seed_run(session_factory, index: int) -> RunRequest:
    async with session_factory() as session:
        conversation = await conversations_repo.create_conversation(
            session, title=f"stress-{index}"
        )
        task = await tasks_repo.create_task(
            session, conversation_id=conversation.id, goal=f"压测任务 {index}"
        )
        message = await conversations_repo.append_message(
            session,
            conversation.id,
            role="user",
            message_type="user_message",
            content=f"压测任务 {index}",
            task_id=task.id,
        )
    return RunRequest(
        conversation_id=conversation.id,
        task_id=task.id,
        user_message_id=message.id,
    )


async def _wait_for_runs(
    session_factory,
    run_ids: list[UUID],
    *,
    wait_seconds: float,
) -> list[str]:
    deadline = time.monotonic() + wait_seconds
    statuses: list[str] = []
    while time.monotonic() < deadline:
        async with session_factory() as session:
            statuses = [(await tasks_repo.get_run(session, run_id)).status for run_id in run_ids]
        if all(status in TERMINAL for status in statuses):
            return statuses
        await asyncio.sleep(0.1)
    raise TimeoutError(f"runs did not finish: {statuses}")


async def _collect(session_factory, run_ids: list[UUID]) -> tuple[list[float], float, dict]:
    async with session_factory() as session:
        rows = (
            await session.execute(
                text("SELECT started_at, finished_at FROM task_run WHERE id = ANY(:ids)"),
                {"ids": run_ids},
            )
        ).all()
        events = (
            await session.execute(
                text(
                    "SELECT run_id, count(*) AS total FROM run_event "
                    "WHERE run_id = ANY(:ids) AND event_type = 'run_started' "
                    "GROUP BY run_id"
                ),
                {"ids": run_ids},
            )
        ).all()
    finished = [row for row in rows if row.started_at and row.finished_at]
    durations = [(row.finished_at - row.started_at).total_seconds() for row in finished]
    wall = 0.0
    if finished:
        wall = (
            max(row.finished_at for row in finished) - min(row.started_at for row in finished)
        ).total_seconds()
    counts = {row.run_id: int(row.total) for row in events}
    return durations, wall, counts


def _worker_command(args: argparse.Namespace) -> list[str]:
    return [
        sys.executable,
        "-m",
        "scripts.stress_queue",
        "--worker",
        "--queue",
        args.queue,
        "--delay",
        str(args.delay),
        "--database-url",
        args.database_url,
        "--redis-url",
        args.redis_url,
    ]


async def _parent_main(args: argparse.Namespace) -> int:
    pool = await create_queue_pool(args.redis_url)
    stop_key = f"stress:stop:{args.queue}"
    workers_key = f"stress:workers:{args.queue}"
    await pool.delete(stop_key, workers_key)
    settings = _settings(args)
    services = await build_services(
        settings,
        # The API side only enqueues; the model is never called here, but
        # ``runtime.start`` refuses to start a run without a configured agent.
        model=_delayed_model(args.delay),
        launcher=QueueLauncher(pool, queue_name=args.queue),
    )
    processes: list[asyncio.subprocess.Process] = []
    try:
        await services.tool_registry.sync_builtins()
        run_ids: list[UUID] = []
        for index in range(args.runs):
            request = await _seed_run(services.session_factory, index)
            run_ids.append(await services.runtime.start(request))

        command = _worker_command(args)
        for _ in range(args.workers):
            processes.append(await asyncio.create_subprocess_exec(*command, cwd=str(Path.cwd())))

        statuses = await _wait_for_runs(
            services.session_factory,
            run_ids,
            wait_seconds=args.timeout,
        )
        await pool.set(stop_key, "1", ex=120)
        for process in processes:
            try:
                await asyncio.wait_for(process.wait(), timeout=20)
            except TimeoutError:
                process.terminate()

        durations, wall, counts = await _collect(services.session_factory, run_ids)
        summary = summarize(durations, wall_seconds=wall)
        workers_started = int(await pool.hlen(workers_key))
        exactly_once = all(counts.get(run_id) == 1 for run_id in run_ids)
        succeeded = sum(1 for status in statuses if status == "succeeded")

        print(f"stress: workers={args.workers} runs={args.runs} delay={args.delay}s")
        print(f"stress: workers_started={workers_started} queue={args.queue}")
        print(
            f"stress: wall={summary['wall_seconds']}s "
            f"throughput={summary['throughput_per_second']} runs/s"
        )
        print(
            f"stress: duration p50={summary['p50_seconds']}s "
            f"p95={summary['p95_seconds']}s max={summary['max_seconds']}s"
        )
        print(f"stress: exactly_once={'ok' if exactly_once else 'FAILED'}")
        print(f"stress: status=succeeded {succeeded}/{args.runs}")

        ok = succeeded == args.runs and exactly_once and workers_started == args.workers
        return 0 if ok else 1
    finally:
        for process in processes:
            if process.returncode is None:
                process.terminate()
        await pool.delete(stop_key, workers_key)
        await close_services(services)
        await pool.aclose()


# -------------------------------------------------------------------- main


def _parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Reportify queue load harness (M27)")
    parser.add_argument("--worker", action="store_true", help="internal worker mode")
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--runs", type=int, default=24)
    parser.add_argument("--delay", type=float, default=0.2)
    parser.add_argument("--timeout", type=float, default=180.0)
    parser.add_argument(
        "--queue",
        default=f"reportify-stress-{uuid4().hex[:8]}",
        help="queue name; isolated per run by default",
    )
    parser.add_argument(
        "--database-url",
        default=os.environ.get("REPORTIFY_TEST_DATABASE_URL")
        or os.environ.get("REPORTIFY_DATABASE_URL")
        or "",
    )
    parser.add_argument(
        "--redis-url",
        default=os.environ.get("REPORTIFY_TEST_REDIS_URL")
        or os.environ.get("REPORTIFY_REDIS_URL")
        or "redis://127.0.0.1:6379/0",
    )
    args = parser.parse_args(argv)
    if not args.database_url:
        parser.error("--database-url or REPORTIFY_TEST_DATABASE_URL is required")
    if args.workers < 1 or args.runs < 1:
        parser.error("--workers and --runs must be positive")
    return args


def main(argv: Sequence[str] | None = None) -> int:
    args = _parse_args(argv)
    entry = _worker_main if args.worker else _parent_main
    return asyncio.run(entry(args))


if __name__ == "__main__":
    sys.exit(main())
