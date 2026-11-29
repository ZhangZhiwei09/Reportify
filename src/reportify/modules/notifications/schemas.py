"""Notification API models."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

NotificationKind = Literal[
    "run_failed",
    "run_timed_out",
    "approval_required",
    "report_generated",
    "schedule_skipped",
    "schedule_failed",
]
NotificationLevel = Literal["info", "warning", "error"]


class NotificationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    kind: str
    level: str
    title: str
    body: str
    task_id: UUID | None = None
    run_id: UUID | None = None
    report_id: UUID | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
    read_at: datetime | None = None
    delivered_at: datetime | None = None
    delivery_error: str | None = None
    created_at: datetime


class UnreadCount(BaseModel):
    unread: int


class MarkAllReadResult(BaseModel):
    updated: int
