"""arq worker bootstrap and jobs (M13).

The worker builds the same service graph as the API (``reportify.bootstrap``) but
without FastAPI. Runs are executed through ``AgentRuntime.execute`` so the run
row, budget, auditing and event contract are identical in both topologies.
"""

from __future__ import annotations

import logging
from typing import Any
from uuid import UUID

from reportify.bootstrap import Services, build_services, close_services
from reportify.core.config import get_settings
from reportify.core.queue import run_request_from_payload

logger = logging.getLogger(__name__)


async def startup(ctx: dict[str, Any]) -> None:
    settings = get_settings()
    # The worker executes jobs in-loop, so it polls cancel flags itself (M16).
    services = await build_services(settings, poll_cancel=True)
    await services.tool_registry.sync_builtins()
    recovered = await services.runtime.recover_stale_runs()
    if recovered:
        logger.warning("worker recovered %s stale runs", recovered)
    ctx["services"] = services
    logger.info("worker ready", extra={"queue": settings.queue_name})


async def shutdown(ctx: dict[str, Any]) -> None:
    services: Services | None = ctx.pop("services", None)
    if services is not None:
        await close_services(services)


async def run_task(ctx: dict[str, Any], run_id: str, payload: dict[str, Any]) -> str:
    """Execute one queued run; returns the terminal status for ARQ's log."""
    services: Services = ctx["services"]
    outcome = await services.runtime.execute(
        UUID(run_id),
        run_request_from_payload(payload),
    )
    return outcome.status


async def resume_run(ctx: dict[str, Any], run_id: str) -> str:
    """Continue a run parked in this or another worker (M16)."""
    services: Services = ctx["services"]
    outcome = await services.runtime.resume(UUID(run_id))
    return outcome.status
