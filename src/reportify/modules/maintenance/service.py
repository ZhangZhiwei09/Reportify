"""Retention cleanup (08 §9, 09 §6).

Rows are deleted by age only; the report files themselves are left to the report
policy. Cleanup runs inside a single transaction guarded by
``pg_try_advisory_xact_lock``, so two processes never purge at the same time and
the lock is released automatically when the transaction ends.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, or_, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from reportify.db.models import (
    DatasetSnapshot,
    Notification,
    RunEvent,
    ToolCallAudit,
    WorkspaceAudit,
)

logger = logging.getLogger(__name__)

MAINTENANCE_LOCK_KEY = 7_412_001


@dataclass(frozen=True)
class RetentionPolicy:
    """Defaults follow 08 §9's retention table."""

    run_event_days: int = 90
    audit_days: int = 180
    workspace_audit_days: int = 90
    snapshot_days: int = 90
    notification_days: int = 30

    def cutoffs(self, now: datetime) -> dict[str, datetime]:
        return {
            "run_event": now - timedelta(days=self.run_event_days),
            "audit": now - timedelta(days=self.audit_days),
            "workspace_audit": now - timedelta(days=self.workspace_audit_days),
            "snapshot": now - timedelta(days=self.snapshot_days),
            "notification": now - timedelta(days=self.notification_days),
        }


class MaintenanceService:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        policy: RetentionPolicy | None = None,
        *,
        enabled: bool = True,
        interval_seconds: float = 3600.0,
    ) -> None:
        self._session_factory = session_factory
        self._policy = policy or RetentionPolicy()
        self._enabled = enabled
        self._interval_seconds = max(60.0, float(interval_seconds))
        self._loop_task: asyncio.Task[None] | None = None

    @property
    def policy(self) -> RetentionPolicy:
        return self._policy

    async def run_once(self, *, now: datetime | None = None) -> dict[str, int]:
        reference = (now or datetime.now(UTC)).astimezone(UTC)
        cutoffs = self._policy.cutoffs(reference)
        async with self._session_factory() as session:
            async with session.begin():
                locked = await session.scalar(
                    text("SELECT pg_try_advisory_xact_lock(:key)"),
                    {"key": MAINTENANCE_LOCK_KEY},
                )
                if not locked:
                    return {"skipped": 1}
                counts: dict[str, int] = {}
                for name, statement in self._statements(cutoffs, reference):
                    result = await session.execute(statement)
                    counts[name] = int(result.rowcount or 0)
        if any(counts.values()):
            logger.info("retention cleanup deleted rows", extra={"counts": counts})
        return counts

    def _statements(
        self,
        cutoffs: dict[str, datetime],
        reference: datetime,
    ) -> list[tuple[str, object]]:
        return [
            (
                "run_event",
                delete(RunEvent).where(RunEvent.created_at < cutoffs["run_event"]),
            ),
            (
                "tool_call_audit",
                delete(ToolCallAudit).where(
                    ToolCallAudit.created_at < cutoffs["audit"]
                ),
            ),
            (
                "workspace_audit",
                delete(WorkspaceAudit).where(
                    WorkspaceAudit.created_at < cutoffs["workspace_audit"]
                ),
            ),
            (
                "dataset_snapshot",
                delete(DatasetSnapshot).where(
                    or_(
                        DatasetSnapshot.created_at < cutoffs["snapshot"],
                        DatasetSnapshot.expires_at < reference,
                    )
                ),
            ),
            (
                "notification",
                delete(Notification).where(
                    Notification.created_at < cutoffs["notification"]
                ),
            ),
        ]

    # ------------------------------------------------------------------- loop

    async def start(self) -> None:
        if not self._enabled or self._loop_task is not None:
            return
        self._loop_task = asyncio.create_task(self._loop(), name="maintenance-loop")

    @property
    def running(self) -> bool:
        return self._loop_task is not None and not self._loop_task.done()

    async def stop(self) -> None:
        task = self._loop_task
        if task is None:
            return
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
        self._loop_task = None

    async def _loop(self) -> None:
        while True:
            try:
                await self.run_once()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - one bad purge must not stop the loop
                logger.exception("retention cleanup failed")
            await asyncio.sleep(self._interval_seconds)
