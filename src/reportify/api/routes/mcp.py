"""MCP Server management routes (07 §5.3)."""

from __future__ import annotations

import csv
import io
import json
import logging
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response, status
from fastapi.responses import RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from reportify.api.deps import (
    get_app_settings,
    get_mcp_hub,
    get_mcp_oauth,
    get_session_factory,
    require_auth,
)
from reportify.core.config import Settings
from reportify.core.errors import InvalidArgument, NotFound
from reportify.db.repositories import tools as tools_repo
from reportify.modules.mcp.hub import MCPHub
from reportify.modules.mcp.oauth import OAUTH_STATE_COOKIE, MCPOAuthService, OAuthError
from reportify.modules.mcp.schemas import (
    DiscoveryResult,
    GrantRequest,
    MCPServerCreate,
    MCPServerRead,
    MCPServerUpdate,
    MCPTestResult,
    MCPToolView,
    OAuthDeviceStart,
    OAuthDeviceStatus,
    OAuthStart,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/mcp", tags=["mcp"], dependencies=[Depends(require_auth)])

# The browser hit this URL without a bearer token; the signed state cookie is the
# authorization proof, so this router deliberately has no auth dependency.
oauth_router = APIRouter(prefix="/api/v1/mcp", tags=["mcp"])


@router.get("/servers", response_model=list[MCPServerRead])
async def list_servers(
    hub: Annotated[MCPHub, Depends(get_mcp_hub)],
) -> list[MCPServerRead]:
    return await hub.list()


@router.post("/servers", response_model=MCPServerRead, status_code=status.HTTP_201_CREATED)
async def create_server(
    payload: MCPServerCreate,
    hub: Annotated[MCPHub, Depends(get_mcp_hub)],
) -> MCPServerRead:
    return await hub.create(payload)


@router.get("/servers/{server_id}", response_model=MCPServerRead)
async def get_server(
    server_id: UUID,
    hub: Annotated[MCPHub, Depends(get_mcp_hub)],
) -> MCPServerRead:
    return await hub.get(server_id)


@router.patch("/servers/{server_id}", response_model=MCPServerRead)
async def update_server(
    server_id: UUID,
    payload: MCPServerUpdate,
    hub: Annotated[MCPHub, Depends(get_mcp_hub)],
) -> MCPServerRead:
    return await hub.update(server_id, payload)


@router.delete("/servers/{server_id}", response_model=MCPServerRead)
async def delete_server(
    server_id: UUID,
    hub: Annotated[MCPHub, Depends(get_mcp_hub)],
) -> MCPServerRead:
    """Soft delete: disable the server and hide its tools."""
    return await hub.disable(server_id)


@router.post("/servers/{server_id}/test", response_model=MCPTestResult)
async def test_server(
    server_id: UUID,
    hub: Annotated[MCPHub, Depends(get_mcp_hub)],
) -> MCPTestResult:
    return await hub.test(server_id)


@router.post("/servers/{server_id}/discover", response_model=DiscoveryResult)
async def discover_tools(
    server_id: UUID,
    hub: Annotated[MCPHub, Depends(get_mcp_hub)],
) -> DiscoveryResult:
    return await hub.discover(server_id)


@router.get("/servers/{server_id}/tools", response_model=list[MCPToolView])
async def list_tools(
    server_id: UUID,
    hub: Annotated[MCPHub, Depends(get_mcp_hub)],
) -> list[MCPToolView]:
    return await hub.list_tools(server_id)


@router.put("/tools/{tool_id}/grant", response_model=MCPToolView)
async def set_grant(
    tool_id: UUID,
    payload: GrantRequest,
    hub: Annotated[MCPHub, Depends(get_mcp_hub)],
) -> MCPToolView:
    return await hub.set_grant(tool_id, payload)


@router.delete("/tools/{tool_id}/grant", response_model=MCPToolView)
async def revoke_grant(
    tool_id: UUID,
    hub: Annotated[MCPHub, Depends(get_mcp_hub)],
) -> MCPToolView:
    return await hub.revoke_grant(tool_id)


@router.post("/servers/{server_id}/oauth/start", response_model=OAuthStart)
async def start_oauth(
    server_id: UUID,
    response: Response,
    oauth: Annotated[MCPOAuthService, Depends(get_mcp_oauth)],
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> OAuthStart:
    """Discover the authorization server and return the consent URL (M15)."""
    redirect_uri = settings.public_base_url.rstrip("/") + "/api/v1/mcp/oauth/callback"
    try:
        start = await oauth.start(server_id, redirect_uri=redirect_uri)
    except OAuthError as exc:
        raise InvalidArgument(exc.detail) from exc
    response.set_cookie(
        OAUTH_STATE_COOKIE,
        start.state,
        max_age=600,
        httponly=True,
        samesite="lax",
        path="/api/v1/mcp",
    )
    return OAuthStart(
        authorization_url=start.authorization_url,
        redirect_uri=start.redirect_uri,
    )


@router.post("/servers/{server_id}/oauth/device", response_model=OAuthDeviceStart)
async def start_oauth_device(
    server_id: UUID,
    oauth: Annotated[MCPOAuthService, Depends(get_mcp_oauth)],
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> OAuthDeviceStart:
    """Start an RFC 8628 device authorization (M23).

    The response carries the human-readable code; the device code stays server
    side and is polled by a background task.
    """
    redirect_uri = settings.public_base_url.rstrip("/") + "/api/v1/mcp/oauth/callback"
    try:
        session = await oauth.start_device(server_id, redirect_uri=redirect_uri)
    except OAuthError as exc:
        raise InvalidArgument(exc.detail) from exc
    return OAuthDeviceStart(
        device_id=session.device_id,
        user_code=session.user_code,
        verification_uri=session.verification_uri,
        verification_uri_complete=session.verification_uri_complete,
        expires_in=session.expires_in,
        interval=int(session.interval),
    )


@router.get("/servers/{server_id}/oauth/device/{device_id}", response_model=OAuthDeviceStatus)
async def oauth_device_status(
    server_id: UUID,
    device_id: str,
    oauth: Annotated[MCPOAuthService, Depends(get_mcp_oauth)],
) -> OAuthDeviceStatus:
    session = oauth.device_status(device_id, server_id)
    return OAuthDeviceStatus(
        device_id=session.device_id,
        server_id=session.server_id,
        status=session.status,
        user_code=session.user_code,
        verification_uri=session.verification_uri,
        error=session.error,
    )


@oauth_router.get("/oauth/callback")
async def oauth_callback(
    request: Request,
    oauth: Annotated[MCPOAuthService, Depends(get_mcp_oauth)],
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
) -> RedirectResponse:
    if error or not code or not state:
        return RedirectResponse("/mcp?oauth=error", status_code=303)
    try:
        await oauth.complete(
            code=code,
            state=state,
            cookie_state=request.cookies.get(OAUTH_STATE_COOKIE),
        )
    except (OAuthError, NotFound) as exc:
        logger.warning("oauth callback failed", extra={"reason": str(exc)[:200]})
        return RedirectResponse("/mcp?oauth=error", status_code=303)
    completed = RedirectResponse("/mcp?oauth=connected", status_code=303)
    completed.delete_cookie(OAUTH_STATE_COOKIE, path="/api/v1/mcp")
    return completed


@router.get("/audits/export.csv")
async def export_audits(
    session_factory: Annotated[async_sessionmaker[AsyncSession], Depends(get_session_factory)],
    limit: Annotated[int, Query(ge=1, le=5000)] = 1000,
    tool_name: str | None = None,
) -> Response:
    """Download the MCP audit trail as CSV (M39, 07 Q3).

    ``arguments_redacted`` is already the redacted copy stored by the audit writer
    (03 §10); this endpoint never re-reads raw arguments.
    """
    async with session_factory() as session:
        rows = await tools_repo.list_audits(
            session,
            source="mcp",
            tool_name=tool_name,
            limit=limit,
        )
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(
        [
            "created_at",
            "tool_name",
            "status",
            "error_code",
            "duration_ms",
            "run_id",
            "arguments_redacted",
        ]
    )
    for row in rows:
        writer.writerow(
            [
                row.created_at.isoformat(),
                row.tool_name,
                row.status,
                row.error_code or "",
                row.duration_ms if row.duration_ms is not None else "",
                str(row.run_id),
                json.dumps(row.arguments_redacted or {}, ensure_ascii=False, sort_keys=True),
            ]
        )
    return Response(
        content=buffer.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="mcp-audits.csv"'},
    )


@router.get("/audits")
async def list_audits(
    session_factory: Annotated[async_sessionmaker[AsyncSession], Depends(get_session_factory)],
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    tool_name: str | None = None,
) -> list[dict]:
    async with session_factory() as session:
        rows = await tools_repo.list_audits(
            session,
            source="mcp",
            tool_name=tool_name,
            limit=limit,
        )
    return [
        {
            "id": str(row.id),
            "run_id": str(row.run_id),
            "tool_name": row.tool_name,
            "status": row.status,
            "error_code": row.error_code,
            "duration_ms": row.duration_ms,
            "arguments_redacted": row.arguments_redacted,
            "result_summary": row.result_summary,
            "created_at": row.created_at.isoformat(),
        }
        for row in rows
    ]
