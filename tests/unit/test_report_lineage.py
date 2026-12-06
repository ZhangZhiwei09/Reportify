"""The report lineage carries the snapshot summary (M36, 04 §7)."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4

from reportify.modules.reports.service import build_lineage


def _snapshot(*, summary: dict | None = None) -> SimpleNamespace:
    now = datetime(2026, 12, 6, 8, 0, tzinfo=UTC)
    return SimpleNamespace(
        id=uuid4(),
        data_source_id=uuid4(),
        purpose="analysis",
        sql="SELECT amount, status FROM public.events LIMIT 10",
        params={},
        row_count=10,
        columns=[{"name": "amount", "native_type": "int4"}],
        summary=summary if summary is not None else {"row_count": 10, "columns": []},
        filters={},
        created_at=now,
    )


def _schema() -> SimpleNamespace:
    return SimpleNamespace(template_name="default")


def test_lineage_exposes_summary_and_columns() -> None:
    snapshot = _snapshot()

    lineage = build_lineage(_schema(), [snapshot], datetime.now(UTC))

    record = lineage["snapshots"][0]
    assert record["summary"]["row_count"] == 10
    assert record["columns"] == [{"name": "amount", "native_type": "int4"}]
    assert lineage["snapshot_ids"] == [str(snapshot.id)]


def test_legacy_snapshot_without_summary_degrades_to_empty() -> None:
    lineage = build_lineage(_schema(), [_snapshot(summary={})], datetime.now(UTC))

    assert lineage["snapshots"][0]["summary"] == {}


def test_lineage_is_ordered_by_snapshot_id() -> None:
    first, second = _snapshot(), _snapshot()

    lineage = build_lineage(_schema(), [second, first], datetime.now(UTC))

    assert lineage["snapshot_ids"] == sorted([str(first.id), str(second.id)])
