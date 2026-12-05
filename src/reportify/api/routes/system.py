"""Health, readiness and capability endpoints."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncEngine

from reportify import __version__
from reportify.api.deps import get_app_settings, get_engine
from reportify.core.config import Settings
from reportify.core.db import check_database
from reportify.core.redis import check_redis

router = APIRouter(prefix="/api/v1", tags=["system"])


@router.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "version": __version__}


@router.get("/ready")
async def ready(
    engine: Annotated[AsyncEngine, Depends(get_engine)],
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> JSONResponse:
    """Readiness: PostgreSQL always, Redis only when the queue is enabled."""
    database_ok = await check_database(engine)
    redis_ok: bool | None = None
    if settings.queue_enabled:
        redis_ok = (
            await check_redis(str(settings.redis_url))
            if settings.redis_url is not None
            else False
        )
    healthy = database_ok and redis_ok is not False
    payload: dict[str, Any] = {
        "status": "ready" if healthy else "not_ready",
        "database": database_ok,
    }
    if redis_ok is not None:
        payload["redis"] = redis_ok
    return JSONResponse(status_code=200 if healthy else 503, content=payload)


@router.get("/config")
async def config(
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> dict[str, Any]:
    """Non-sensitive capabilities; never returns a secret value (07 §5.5)."""
    return {
        "version": __version__,
        "app_env": settings.app_env,
        "model": {
            "configured": settings.model_configured,
            "name": settings.deepseek_model,
        },
        "auth_required": settings.auth_token is not None,
        "features": {
            "mcp": True,
            "skills": True,
            "report_templates": True,
            "reports": True,
            "approvals": True,
            "scheduler": True,
            "memory": True,
            "notifications": True,
            "maintenance": settings.maintenance_enabled,
        },
        "limits": {
            "run_request_limit": settings.run_request_limit,
            "run_tool_calls_limit": settings.run_tool_calls_limit,
            "run_total_tokens_limit": settings.run_total_tokens_limit,
            "run_timeout_seconds": settings.run_timeout_seconds,
            "max_concurrent_runs": settings.max_concurrent_runs,
            "max_prompt_chars": settings.max_prompt_chars,
            "history_char_budget": settings.history_char_budget,
        },
        "mcp": {
            "allow_loopback": settings.allow_loopback,
            "read_timeout_seconds": settings.mcp_read_timeout_seconds,
        },
        "scheduler": {
            "loop_enabled": settings.scheduler_enabled,
            "tick_seconds": settings.scheduler_tick_seconds,
        },
        "memory": {
            "enabled": settings.memory_enabled,
            "max_items": settings.memory_max_items,
        },
        "approvals": {
            "timeout_seconds": settings.approval_timeout_seconds,
        },
        "notifications": {
            "webhook_configured": settings.notify_webhook_url is not None,
        },
        "maintenance": {
            "enabled": settings.maintenance_enabled,
            "interval_seconds": settings.maintenance_interval_seconds,
            "retention": {
                "run_event_days": settings.retention_run_event_days,
                "audit_days": settings.retention_audit_days,
                "workspace_audit_days": settings.retention_workspace_audit_days,
                "snapshot_days": settings.retention_snapshot_days,
                "notification_days": settings.retention_notification_days,
            },
        },
    }
