"""ARQ entrypoint: ``uv run arq reportify.workers.arq_settings.WorkerSettings``."""

from __future__ import annotations

from arq.connections import RedisSettings

from reportify.core.config import Settings, get_settings
from reportify.workers.bootstrap import resume_run, run_task, shutdown, startup


def _settings() -> Settings:
    return get_settings()


def _redis_settings() -> RedisSettings:
    settings = _settings()
    if settings.redis_url is None:
        raise RuntimeError(
            "REPORTIFY_REDIS_URL is required to run the arq worker"
        )
    return RedisSettings.from_dsn(str(settings.redis_url))


class WorkerSettings:
    """Attributes consumed by the arq CLI."""

    functions = [run_task, resume_run]
    on_startup = startup
    on_shutdown = shutdown
    redis_settings = _redis_settings()
    queue_name = _settings().queue_name
    max_jobs = _settings().max_concurrent_runs
    job_timeout = _settings().queue_job_timeout_seconds
    max_tries = 1
    health_check_interval = 30
