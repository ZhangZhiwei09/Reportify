"""A real query stores a value-free summary on its snapshot (M36, 04 §7)."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

from reportify.db.models import DatasetSnapshot
from reportify.modules.connectors.schemas import ColumnRef, QuerySpec
from reportify.modules.reports.service import build_lineage

ALLOWED_KEYS = {"name", "null", "kind", "min", "max", "mean", "sum", "distinct"}


async def _execute(registry, metadata_service, data_source, sample_schema, session_factory):
    await metadata_service.sync(data_source.id)
    connector = await registry.get(data_source.id)
    spec = QuerySpec(
        table=f"{sample_schema}.events",
        columns=[
            ColumnRef(name="id"),
            ColumnRef(name="duration"),
            ColumnRef(name="status"),
            ColumnRef(name="note"),
        ],
        order_by=[{"column": "id", "direction": "asc"}],
        limit=25,
    )
    result = await connector.execute(spec)
    async with session_factory() as session:
        snapshot = await session.get(DatasetSnapshot, result.snapshot_id)
    assert snapshot is not None
    return result, snapshot


async def test_execute_stores_a_summary_on_the_snapshot(
    registry,
    metadata_service,
    data_source,
    sample_schema,
    session_factory,
) -> None:
    _, snapshot = await _execute(
        registry, metadata_service, data_source, sample_schema, session_factory
    )

    summary = snapshot.summary
    assert summary["row_count"] == snapshot.row_count
    assert summary["row_count"] > 0
    assert summary["column_count"] == 4
    duration = next(item for item in summary["columns"] if item["name"] == "duration")
    assert duration["kind"] == "numeric"
    assert duration["min"] <= duration["mean"] <= duration["max"]
    status = next(item for item in summary["columns"] if item["name"] == "status")
    assert status["kind"] == "other"
    assert status["distinct"] >= 1


async def test_summary_carries_no_raw_values(
    registry,
    metadata_service,
    data_source,
    sample_schema,
    session_factory,
) -> None:
    _, snapshot = await _execute(
        registry, metadata_service, data_source, sample_schema, session_factory
    )

    for entry in snapshot.summary["columns"]:
        assert set(entry) <= ALLOWED_KEYS, entry
    # The events table has a free-text `note` column; its content must not leak.
    note = next(item for item in snapshot.summary["columns"] if item["name"] == "note")
    assert note["kind"] in {"other", "empty"}
    assert "value" not in note and "values" not in note


async def test_report_lineage_surfaces_the_summary(
    registry,
    metadata_service,
    data_source,
    sample_schema,
    session_factory,
) -> None:
    _, snapshot = await _execute(
        registry, metadata_service, data_source, sample_schema, session_factory
    )

    lineage = build_lineage(SimpleNamespace(template_name="default"), [snapshot], datetime.now(UTC))

    record = lineage["snapshots"][0]
    assert record["summary"]["row_count"] == snapshot.row_count
    assert [column["name"] for column in record["columns"]] == [
        "id",
        "duration",
        "status",
        "note",
    ]
