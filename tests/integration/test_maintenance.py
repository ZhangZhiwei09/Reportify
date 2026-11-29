from __future__ import annotations

from datetime import UTC, datetime

import pytest
from sqlalchemy import text

from reportify.db.models import Notification, RunEvent, ToolCallAudit, WorkspaceAudit
from reportify.db.repositories import conversations as conversations_repo
from reportify.db.repositories import tasks as tasks_repo
from reportify.modules.maintenance.service import (
    MAINTENANCE_LOCK_KEY,
    MaintenanceService,
    RetentionPolicy,
)
from reportify.modules.notifications.service import NotificationService

OLD = "2020-01-01T00:00:00+00:00"


def test_policy_defaults_follow_the_retention_table() -> None:
    policy = RetentionPolicy()
    assert policy.run_event_days == 90
    assert policy.audit_days == 180
    assert policy.notification_days == 30


def test_cutoffs_shift_by_days() -> None:
    now = datetime(2030, 6, 1, tzinfo=UTC)
    cutoffs = RetentionPolicy().cutoffs(now)
    assert (now - cutoffs["run_event"]).days == 90
    assert (now - cutoffs["audit"]).days == 180
    assert (now - cutoffs["notification"]).days == 30


@pytest.mark.parametrize("days", [1, 30, 90, 180])
def test_cutoff_respects_configured_days(days: int) -> None:
    now = datetime(2030, 1, 1, tzinfo=UTC)
    policy = RetentionPolicy(run_event_days=days)
    assert (now - policy.cutoffs(now)["run_event"]).days == days


async def test_retention_purges_only_expired_rows(
    session_factory,
    seeded_snapshot,
    database_url,
) -> None:
    now = datetime.now(UTC)
    old_row = datetime.fromisoformat(OLD)
    async with session_factory() as session:
        conversation = await conversations_repo.create_conversation(
            session, title="retention"
        )
        task = await tasks_repo.create_task(
            session, conversation_id=conversation.id, goal="old rows"
        )
        run = await tasks_repo.create_run(
            session,
            task_id=task.id,
            conversation_id=conversation.id,
            model_name="scripted",
        )
        session.add_all(
            [
                RunEvent(
                    run_id=run.id,
                    sequence=1,
                    event_type="plan",
                    payload={},
                    created_at=old_row,
                ),
                RunEvent(
                    run_id=run.id,
                    sequence=2,
                    event_type="plan",
                    payload={},
                    created_at=now,
                ),
                ToolCallAudit(
                    run_id=run.id,
                    tool_name="load_skill",
                    source="builtin",
                    status="succeeded",
                    arguments_redacted={},
                    result_summary={},
                    created_at=old_row,
                ),
                WorkspaceAudit(
                    file_path="old.md",
                    content_hash="h",
                    action="loaded",
                    detail={},
                    created_at=old_row,
                ),
                Notification(
                    kind="run_failed",
                    level="error",
                    title="old notification",
                    created_at=old_row,
                ),
            ]
        )
        await session.commit()

    async with session_factory() as session:
        await session.execute(
            text("UPDATE dataset_snapshot SET created_at = :ts WHERE id = :id"),
            {"ts": old_row, "id": str(seeded_snapshot["snapshot_id"])},
        )
        await session.commit()

    counts = await MaintenanceService(session_factory).run_once(now=now)

    assert counts["run_event"] == 1
    assert counts["tool_call_audit"] == 1
    assert counts["workspace_audit"] == 1
    assert counts["dataset_snapshot"] == 1
    assert counts["notification"] == 1

    async with session_factory() as session:
        remaining = await session.scalar(
            text("SELECT count(*) FROM run_event WHERE run_id = :run"),
            {"run": run.id},
        )
    assert remaining == 1


async def test_run_once_skips_when_another_process_holds_the_lock(
    session_factory,
) -> None:
    async with session_factory() as blocker:
        async with blocker.begin():
            locked = await blocker.scalar(
                text("SELECT pg_try_advisory_xact_lock(:key)"),
                {"key": MAINTENANCE_LOCK_KEY},
            )
            assert locked is True
            counts = await MaintenanceService(session_factory).run_once()
    assert counts == {"skipped": 1}


async def test_recent_notifications_are_kept(session_factory) -> None:
    service = NotificationService(session_factory)
    await service.notify(kind="run_failed", level="error", title="kept")
    counts = await MaintenanceService(session_factory).run_once()
    assert counts.get("notification", 0) == 0
    assert await service.unread_count() >= 1
