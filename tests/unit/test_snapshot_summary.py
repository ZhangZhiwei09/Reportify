"""Snapshot summaries are aggregate-only and deterministic (M36, 04 §7)."""

from __future__ import annotations

import json
from decimal import Decimal

from reportify.modules.connectors.schemas import ColumnSchema
from reportify.modules.connectors.summary import MAX_SUMMARY_COLUMNS, summarize


def _column(name: str) -> ColumnSchema:
    return ColumnSchema(name=name, native_type="text", normalized_type="string", nullable=True)


def _entry(summary: dict, name: str) -> dict:
    return next(item for item in summary["columns"] if item["name"] == name)


def test_empty_result_still_describes_its_shape() -> None:
    summary = summarize([_column("a"), _column("b")], [])

    assert summary["row_count"] == 0
    assert summary["column_count"] == 2
    assert summary["truncated"] is False
    assert [item["kind"] for item in summary["columns"]] == ["empty", "empty"]


def test_numeric_column_gets_range_and_totals() -> None:
    columns = [_column("amount")]
    rows = [[1], [2], [3], [None]]

    entry = _entry(summarize(columns, rows), "amount")

    assert entry["kind"] == "numeric"
    assert entry["null"] == 1
    assert entry["min"] == 1.0
    assert entry["max"] == 3.0
    assert entry["mean"] == 2.0
    assert entry["sum"] == 6.0


def test_decimal_values_are_normalised_to_floats() -> None:
    entry = _entry(
        summarize([_column("price")], [[Decimal("1.5")], [Decimal("2.5")]]),
        "price",
    )

    assert entry["kind"] == "numeric"
    assert entry["sum"] == 4.0
    assert json.dumps(entry)  # JSONB gets a plain float, not a Decimal


def test_booleans_are_not_averaged_into_numbers() -> None:
    entry = _entry(summarize([_column("active")], [[True], [False], [True]]), "active")

    assert entry["kind"] == "other"
    assert entry["distinct"] == 2
    assert "mean" not in entry


def test_categorical_column_reports_cardinality_without_values() -> None:
    rows = [["alice@example.com"], ["bob@example.com"], ["alice@example.com"], [None]]

    entry = _entry(summarize([_column("email")], rows), "email")

    assert entry["kind"] == "other"
    assert entry["distinct"] == 2
    assert entry["null"] == 1
    # No raw value may survive into the summary.
    assert "alice@example.com" not in json.dumps(entry)
    assert set(entry) == {"name", "null", "kind", "distinct"}


def test_wide_tables_are_truncated() -> None:
    columns = [_column(f"c{index}") for index in range(MAX_SUMMARY_COLUMNS + 1)]

    summary = summarize(columns, [[index for index in range(len(columns))]])

    assert summary["truncated"] is True
    assert summary["column_count"] == MAX_SUMMARY_COLUMNS + 1
    assert len(summary["columns"]) == MAX_SUMMARY_COLUMNS


def test_ragged_rows_do_not_raise() -> None:
    summary = summarize([_column("a"), _column("b")], [[1], [1, 2]])

    assert summary["row_count"] == 2
    assert _entry(summary, "b")["null"] == 0
