"""Durable notification entity (M12)."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, Text, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from reportify.db.models.base import Base

NOTIFICATION_KINDS = (
    "'run_failed', 'run_timed_out', 'approval_required', "
    "'report_generated', 'schedule_skipped', 'schedule_failed'"
)
NOTIFICATION_LEVELS = "'info', 'warning', 'error'"


class Notification(Base):
    """One user-visible event that is not tied to an open SSE connection."""

    __tablename__ = "notification"
    __table_args__ = (
        CheckConstraint(f"kind IN ({NOTIFICATION_KINDS})", name="kind_valid"),
        CheckConstraint(f"level IN ({NOTIFICATION_LEVELS})", name="level_valid"),
        Index("ix_notification_created_at", "created_at"),
        Index(
            "ix_notification_unread",
            "created_at",
            postgresql_where=text("read_at IS NULL"),
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    level: Mapped[str] = mapped_column(String(8), nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    task_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("analysis_task.id", ondelete="SET NULL"),
        nullable=True,
    )
    run_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("task_run.id", ondelete="SET NULL"),
        nullable=True,
    )
    report_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("report_ref.id", ondelete="SET NULL"),
        nullable=True,
    )
    payload: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    delivered_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    delivery_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
