"""Notifications: persist user-visible events and push them to a webhook.

The delivery path is deliberately best-effort: a broken webhook must never fail a
run, so every transport error is recorded on the row and swallowed. The URL goes
through the same SSRF policy as MCP endpoints (03 §11.2).
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import httpx2
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from reportify.core.errors import NotFound
from reportify.core.ssrf import SSRFError, validate_url
from reportify.db.models import Notification
from reportify.modules.notifications.schemas import NotificationRead

logger = logging.getLogger(__name__)

MAX_TITLE_CHARS = 200
MAX_BODY_CHARS = 4_000
MAX_ERROR_CHARS = 500


class NotificationService:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        webhook_url: str | None = None,
        allow_loopback: bool = False,
        timeout_seconds: float = 5.0,
    ) -> None:
        self._session_factory = session_factory
        self._webhook_url = webhook_url
        self._allow_loopback = allow_loopback
        self._timeout_seconds = max(0.5, timeout_seconds)

    @property
    def webhook_configured(self) -> bool:
        return bool(self._webhook_url)

    async def notify(
        self,
        *,
        kind: str,
        level: str,
        title: str,
        body: str = "",
        task_id: UUID | None = None,
        run_id: UUID | None = None,
        report_id: UUID | None = None,
        payload: dict[str, Any] | None = None,
    ) -> UUID:
        async with self._session_factory() as session:
            notification = Notification(
                kind=kind,
                level=level,
                title=title[:MAX_TITLE_CHARS],
                body=body[:MAX_BODY_CHARS],
                task_id=task_id,
                run_id=run_id,
                report_id=report_id,
                payload=payload or {},
            )
            session.add(notification)
            await session.commit()
            await session.refresh(notification)
            notification_id = notification.id
            created_at = notification.created_at

        await self._deliver(
            notification_id=notification_id,
            kind=kind,
            level=level,
            title=title,
            body=body,
            task_id=task_id,
            run_id=run_id,
            report_id=report_id,
            payload=payload or {},
            created_at=created_at,
        )
        return notification_id

    async def list(
        self,
        *,
        unread_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> list[NotificationRead]:
        async with self._session_factory() as session:
            query = select(Notification).order_by(Notification.created_at.desc())
            if unread_only:
                query = query.where(Notification.read_at.is_(None))
            rows = (
                await session.execute(query.limit(limit).offset(offset))
            ).scalars().all()
            return [NotificationRead.model_validate(row) for row in rows]

    async def unread_count(self) -> int:
        async with self._session_factory() as session:
            total = await session.scalar(
                select(func.count(Notification.id)).where(
                    Notification.read_at.is_(None)
                )
            )
        return int(total or 0)

    async def mark_read(self, notification_id: UUID) -> NotificationRead:
        async with self._session_factory() as session:
            notification = await session.get(Notification, notification_id)
            if notification is None:
                raise NotFound(f"notification not found: {notification_id}")
            if notification.read_at is None:
                notification.read_at = datetime.now(UTC)
                await session.commit()
                await session.refresh(notification)
            return NotificationRead.model_validate(notification)

    async def mark_all_read(self) -> int:
        async with self._session_factory() as session:
            rows = (
                await session.execute(
                    select(Notification).where(Notification.read_at.is_(None))
                )
            ).scalars().all()
            now = datetime.now(UTC)
            for row in rows:
                row.read_at = now
            await session.commit()
        return len(rows)

    # ------------------------------------------------------------- transport

    async def _deliver(
        self,
        *,
        notification_id: UUID,
        kind: str,
        level: str,
        title: str,
        body: str,
        task_id: UUID | None,
        run_id: UUID | None,
        report_id: UUID | None,
        payload: dict[str, Any],
        created_at: datetime,
    ) -> None:
        url = self._webhook_url
        if not url:
            return
        try:
            validate_url(url, allow_loopback=self._allow_loopback)
        except SSRFError as exc:
            await self._record_delivery(notification_id, error=f"ssrf: {exc.reason}")
            return

        document = {
            "id": str(notification_id),
            "kind": kind,
            "level": level,
            "title": title,
            "body": body,
            "task_id": str(task_id) if task_id else None,
            "run_id": str(run_id) if run_id else None,
            "report_id": str(report_id) if report_id else None,
            "payload": payload,
            "created_at": created_at.isoformat(),
        }
        try:
            async with httpx2.AsyncClient(timeout=self._timeout_seconds) as client:
                response = await client.post(url, json=document)
                response.raise_for_status()
        except Exception as exc:  # noqa: BLE001 - delivery must never raise
            logger.warning(
                "webhook delivery failed",
                extra={"notification_id": str(notification_id), "kind": kind},
            )
            await self._record_delivery(
                notification_id,
                error=f"{type(exc).__name__}: {exc}",
            )
        else:
            await self._record_delivery(notification_id, delivered=True)

    async def _record_delivery(
        self,
        notification_id: UUID,
        *,
        delivered: bool = False,
        error: str | None = None,
    ) -> None:
        async with self._session_factory() as session:
            notification = await session.get(Notification, notification_id)
            if notification is None:
                return
            if delivered:
                notification.delivered_at = datetime.now(UTC)
                notification.delivery_error = None
            else:
                notification.delivery_error = (error or "delivery failed")[
                    :MAX_ERROR_CHARS
                ]
            await session.commit()
