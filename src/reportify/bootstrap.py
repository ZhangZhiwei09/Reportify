"""Service assembly shared by the API and the arq worker (M13).

Before M13 this wiring lived inline in ``api/app.py``. The worker needs exactly
the same graph minus the HTTP-only pieces, so it is built once here.
"""

from __future__ import annotations

from dataclasses import dataclass

from pydantic_ai.models import Model
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from reportify.core.config import Settings
from reportify.core.db import create_engine, create_session_factory
from reportify.core.events import EventBroker, EventFanout, EventPublisher
from reportify.modules.connectors.base import ConnectorRegistry
from reportify.modules.connectors.metadata import MetadataService
from reportify.modules.connectors.profiling import ProfilingService
from reportify.modules.maintenance.service import MaintenanceService, RetentionPolicy
from reportify.modules.mcp.hub import MCPHub
from reportify.modules.mcp.oauth import MCPOAuthService
from reportify.modules.mcp.runtime import MCPRuntime
from reportify.modules.memory.service import MemoryService
from reportify.modules.notifications.service import NotificationService
from reportify.modules.reports.service import ReportService
from reportify.modules.runtime.agent_factory import build_agent, build_model
from reportify.modules.runtime.context import ContextAssembler
from reportify.modules.runtime.runtime import AgentRuntime
from reportify.modules.runtime.schemas import ResumeLauncher, RunLauncher
from reportify.modules.security.secrets import SecretService
from reportify.modules.tools.registry import ToolRegistry
from reportify.modules.workspace.loader import WorkspaceLoader


@dataclass
class Services:
    settings: Settings
    engine: AsyncEngine
    session_factory: async_sessionmaker[AsyncSession]
    secret_service: SecretService
    connector_registry: ConnectorRegistry
    tool_registry: ToolRegistry
    event_broker: EventBroker
    event_publisher: EventPublisher
    notification_service: NotificationService
    report_service: ReportService
    maintenance_service: MaintenanceService
    memory_service: MemoryService
    workspace_loader: WorkspaceLoader
    assembler: ContextAssembler
    metadata_service: MetadataService
    profiling_service: ProfilingService
    mcp_hub: MCPHub
    mcp_runtime: MCPRuntime
    mcp_oauth: MCPOAuthService
    runtime: AgentRuntime


async def build_services(
    settings: Settings,
    *,
    model: Model | None = None,
    launcher: RunLauncher | None = None,
    resume_launcher: ResumeLauncher | None = None,
    poll_cancel: bool = False,
    fanout: EventFanout | None = None,
) -> Services:
    engine = create_engine(settings)
    session_factory = create_session_factory(engine)
    secret_service = SecretService(settings.secret_key, settings.key_version)
    connector_registry = ConnectorRegistry(session_factory, secret_service)
    tool_registry = ToolRegistry(session_factory)
    event_broker = EventBroker(fanout=fanout)
    event_publisher = EventPublisher(session_factory, event_broker)
    notification_service = NotificationService(
        session_factory,
        webhook_url=(
            settings.notify_webhook_url.get_secret_value()
            if settings.notify_webhook_url is not None
            else None
        ),
        allow_loopback=settings.allow_loopback,
        timeout_seconds=settings.notify_webhook_timeout_seconds,
    )
    report_service = ReportService(
        session_factory,
        settings.reports_dir,
        notifications=notification_service,
    )
    maintenance_service = MaintenanceService(
        session_factory,
        RetentionPolicy(
            run_event_days=settings.retention_run_event_days,
            audit_days=settings.retention_audit_days,
            workspace_audit_days=settings.retention_workspace_audit_days,
            snapshot_days=settings.retention_snapshot_days,
            notification_days=settings.retention_notification_days,
        ),
        enabled=settings.maintenance_enabled,
        interval_seconds=settings.maintenance_interval_seconds,
    )
    memory_service = MemoryService(session_factory, max_items=settings.memory_max_items)
    workspace_loader = WorkspaceLoader(settings.workspace_dir)
    metadata_service = MetadataService(session_factory, connector_registry)
    profiling_service = ProfilingService(
        session_factory,
        connector_registry,
        mode=settings.profiling_sample_mode,
    )
    assembler = ContextAssembler(
        session_factory,
        char_budget=settings.instructions_char_budget,
        history_char_budget=settings.history_char_budget,
        history_keep_recent=settings.history_keep_recent,
        history_digest_chars=settings.history_digest_chars,
        memory=memory_service if settings.memory_enabled else None,
        memory_limit=settings.memory_max_items,
    )

    resolved_model = model if model is not None else build_model(settings)
    agent = build_agent(resolved_model, settings) if resolved_model is not None else None
    mcp_oauth = MCPOAuthService(
        session_factory,
        secret_service,
        state_key=settings.secret_key.get_secret_value(),
        allow_loopback=settings.allow_loopback,
        timeout=settings.mcp_connect_timeout_seconds,
    )
    mcp_hub = MCPHub(
        session_factory,
        secret_service,
        allow_loopback=settings.allow_loopback,
        connect_timeout=settings.mcp_connect_timeout_seconds,
        read_timeout=settings.mcp_read_timeout_seconds,
        oauth=mcp_oauth,
    )
    mcp_runtime = MCPRuntime(
        session_factory,
        secret_service,
        allow_loopback=settings.allow_loopback,
        connect_timeout=settings.mcp_connect_timeout_seconds,
        read_timeout=settings.mcp_read_timeout_seconds,
        probe_timeout=settings.mcp_probe_timeout_seconds,
        oauth=mcp_oauth,
    )
    runtime = AgentRuntime(
        settings=settings,
        session_factory=session_factory,
        registry=tool_registry,
        connectors=connector_registry,
        metadata=metadata_service,
        profiling=profiling_service,
        reports=report_service,
        workspace_loader=workspace_loader,
        assembler=assembler,
        events=event_publisher,
        agent=agent,
        mcp=mcp_runtime,
        notifications=notification_service,
        launcher=launcher,
        resume_launcher=resume_launcher,
        poll_cancel=poll_cancel,
    )
    return Services(
        settings=settings,
        engine=engine,
        session_factory=session_factory,
        secret_service=secret_service,
        connector_registry=connector_registry,
        tool_registry=tool_registry,
        event_broker=event_broker,
        event_publisher=event_publisher,
        notification_service=notification_service,
        report_service=report_service,
        maintenance_service=maintenance_service,
        memory_service=memory_service,
        workspace_loader=workspace_loader,
        assembler=assembler,
        metadata_service=metadata_service,
        profiling_service=profiling_service,
        mcp_hub=mcp_hub,
        mcp_runtime=mcp_runtime,
        mcp_oauth=mcp_oauth,
        runtime=runtime,
    )


async def close_services(services: Services) -> None:
    await services.mcp_oauth.aclose()
    await services.runtime.shutdown()
    await services.connector_registry.close_all()
    await services.engine.dispose()
