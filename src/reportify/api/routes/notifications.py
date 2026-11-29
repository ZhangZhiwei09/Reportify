"""Notification routes (M12)."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from reportify.api.deps import get_notification_service, require_auth
from reportify.modules.notifications.schemas import (
    MarkAllReadResult,
    NotificationRead,
    UnreadCount,
)
from reportify.modules.notifications.service import NotificationService

router = APIRouter(
    prefix="/api/v1/notifications",
    tags=["notifications"],
    dependencies=[Depends(require_auth)],
)


@router.get("", response_model=list[NotificationRead])
async def list_notifications(
    service: Annotated[NotificationService, Depends(get_notification_service)],
    unread_only: bool = False,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[NotificationRead]:
    return await service.list(unread_only=unread_only, limit=limit, offset=offset)


@router.get("/unread-count", response_model=UnreadCount)
async def unread_count(
    service: Annotated[NotificationService, Depends(get_notification_service)],
) -> UnreadCount:
    return UnreadCount(unread=await service.unread_count())


@router.post("/read-all", response_model=MarkAllReadResult)
async def mark_all_read(
    service: Annotated[NotificationService, Depends(get_notification_service)],
) -> MarkAllReadResult:
    return MarkAllReadResult(updated=await service.mark_all_read())


@router.post("/{notification_id}/read", response_model=NotificationRead)
async def mark_read(
    notification_id: UUID,
    service: Annotated[NotificationService, Depends(get_notification_service)],
) -> NotificationRead:
    return await service.mark_read(notification_id)
