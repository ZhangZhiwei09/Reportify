"""FastAPI application factory."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic_ai.models import Model

from reportify import __version__, bootstrap
from reportify.api.middleware import SecurityHeadersMiddleware
from reportify.api.routes.conversations import router as conversations_router
from reportify.api.routes.data_sources import router as data_sources_router
from reportify.api.routes.maintenance import router as maintenance_router
from reportify.api.routes.mcp import oauth_router as mcp_oauth_router
from reportify.api.routes.mcp import router as mcp_router
from reportify.api.routes.memory import router as memory_router
from reportify.api.routes.notifications import router as notifications_router
from reportify.api.routes.pages import router as pages_router
from reportify.api.routes.report_templates import router as report_templates_router
from reportify.api.routes.reports import router as reports_router
from reportify.api.routes.runs import router as runs_router
from reportify.api.routes.schedules import router as schedules_router
from reportify.api.routes.skills import router as skills_router
from reportify.api.routes.system import router as system_router
from reportify.api.routes.tasks import router as tasks_router
from reportify.api.routes.workspace import router as workspace_router
from reportify.core.config import Settings, get_settings
from reportify.core.errors import ApiError
from reportify.core.events import RedisFanout
from reportify.core.logging import configure_logging
from reportify.core.netenv import ensure_loopback_bypasses_proxy
from reportify.core.queue import QueueLauncher, create_queue_pool
from reportify.core.telemetry import configure_telemetry
from reportify.modules.connectors.data_source_service import DataSourceService
from reportify.modules.connectors.errors import DataLayerError
from reportify.modules.conversation.service import ConversationService
from reportify.modules.reports.templates import ReportTemplateService
from reportify.modules.runtime.agent_factory import build_model
from reportify.modules.scheduler.service import SchedulerService
from reportify.modules.skills.service import SkillService
from reportify.modules.workspace.service import WorkspaceService

logger = logging.getLogger(__name__)

PACKAGE_ROOT = Path(__file__).resolve().parents[1]
TEMPLATE_DIR = PACKAGE_ROOT / "templates"
STATIC_DIR = PACKAGE_ROOT / "static"


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings: Settings = app.state.settings
    configure_logging(settings.log_level)
    configure_telemetry(settings)
    ensure_loopback_bypasses_proxy()

    fanout: RedisFanout | None = None
    queue_pool: Any = None
    redis_client: Any = None
    launcher = None
    if settings.queue_enabled:
        if settings.redis_url is None:
            raise RuntimeError(
                "REPORTIFY_REDIS_URL is required when REPORTIFY_QUEUE_ENABLED=true"
            )
        import redis.asyncio as redis_async

        redis_client = redis_async.from_url(
            str(settings.redis_url),
            decode_responses=True,
        )
        fanout = RedisFanout(redis_client)
        queue_pool = await create_queue_pool(str(settings.redis_url))
        launcher = QueueLauncher(queue_pool, queue_name=settings.queue_name)

    model = app.state.model if app.state.model is not None else build_model(settings)
    services = await bootstrap.build_services(
        settings,
        model=model,
        launcher=launcher,
        resume_launcher=launcher.resume if launcher is not None else None,
        fanout=fanout,
    )

    app.state.engine = services.engine
    app.state.session_factory = services.session_factory
    app.state.secret_service = services.secret_service
    app.state.connector_registry = services.connector_registry
    app.state.tool_registry = services.tool_registry
    app.state.event_publisher = services.event_publisher
    app.state.report_service = services.report_service
    app.state.memory_service = services.memory_service
    app.state.notification_service = services.notification_service
    app.state.maintenance_service = services.maintenance_service
    app.state.conversation_service = ConversationService(
        services.session_factory,
        max_prompt_chars=settings.max_prompt_chars,
    )
    app.state.data_source_service = DataSourceService(
        services.session_factory,
        services.secret_service,
        services.connector_registry,
    )
    app.state.metadata_service = services.metadata_service
    app.state.profiling_service = services.profiling_service
    app.state.workspace = services.workspace_loader.load()
    app.state.runtime = services.runtime
    app.state.scheduler = SchedulerService(
        services.session_factory,
        services.runtime,
        enabled=settings.scheduler_enabled,
        tick_seconds=settings.scheduler_tick_seconds,
        batch_size=settings.scheduler_batch_size,
        notifications=services.notification_service,
    )
    app.state.mcp_hub = services.mcp_hub
    app.state.mcp_runtime = services.mcp_runtime
    app.state.mcp_oauth = services.mcp_oauth
    app.state.skill_service = SkillService(services.workspace_loader)
    app.state.template_service = ReportTemplateService(services.workspace_loader)
    app.state.workspace_service = WorkspaceService(
        services.workspace_loader,
        services.session_factory,
    )
    app.state.queue_pool = queue_pool

    try:
        await services.tool_registry.sync_builtins()
        recovered = await services.runtime.recover_stale_runs()
        if recovered:
            logger.warning("recovered %s stale runs", recovered)
        await app.state.scheduler.start()
        await services.maintenance_service.start()
        yield
    finally:
        await services.maintenance_service.stop()
        await app.state.scheduler.stop()
        await bootstrap.close_services(services)
        if queue_pool is not None:
            await queue_pool.aclose()
        if redis_client is not None:
            await redis_client.aclose()


def create_app(settings: Settings | None = None, *, model: Model | None = None) -> FastAPI:
    resolved = settings or get_settings()
    app = FastAPI(title="Reportify", version=__version__, lifespan=lifespan)
    app.state.settings = resolved
    app.state.model = model
    app.state.templates = Jinja2Templates(directory=str(TEMPLATE_DIR))
    app.add_middleware(SecurityHeadersMiddleware)
    if STATIC_DIR.is_dir():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.exception_handler(ApiError)
    async def api_error_handler(request: Request, exc: ApiError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content=exc.body(instance=request.url.path),
            headers={"Cache-Control": "no-store"},
        )

    @app.exception_handler(DataLayerError)
    async def data_layer_error_handler(
        request: Request,
        exc: DataLayerError,
    ) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "code": exc.code,
                "detail": exc.detail,
                "retryable": exc.retryable,
            },
        )

    app.include_router(system_router)
    app.include_router(data_sources_router)
    app.include_router(conversations_router)
    app.include_router(tasks_router)
    app.include_router(runs_router)
    app.include_router(schedules_router)
    app.include_router(reports_router)
    app.include_router(mcp_router)
    app.include_router(mcp_oauth_router)
    app.include_router(memory_router)
    app.include_router(notifications_router)
    app.include_router(maintenance_router)
    app.include_router(skills_router)
    app.include_router(report_templates_router)
    app.include_router(workspace_router)
    app.include_router(pages_router)
    return app
