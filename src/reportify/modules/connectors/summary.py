"""Aggregate-only statistics for a query snapshot (M36, 04 §7).

A report has to stay explainable after the underlying data changes. Keeping the
rows would mean copying the data source — and copying whatever personal data it
holds (backlog B4). So a snapshot stores *shape*, not content: how many rows, how
many columns, how many nulls, and for numeric columns the min/max/mean/sum.
Categorical columns expose only their cardinality, never their values.

The result is bounded (at most ``MAX_SUMMARY_COLUMNS`` columns), deterministic
(floats rounded, no clock), and JSON-serialisable so it lands in JSONB unchanged.
"""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal
from typing import Any

from reportify.modules.connectors.schemas import ColumnSchema

MAX_SUMMARY_COLUMNS = 64
_PRECISION = 6


def summarize(columns: Sequence[ColumnSchema], rows: Sequence[Sequence[Any]]) -> dict[str, Any]:
    """Return the value-free summary stored on ``dataset_snapshot.summary``."""
    limit = min(len(columns), MAX_SUMMARY_COLUMNS)
    entries = [
        _summarize_column(columns[index], _column_values(rows, index)) for index in range(limit)
    ]
    return {
        "row_count": len(rows),
        "column_count": len(columns),
        "truncated": len(columns) > MAX_SUMMARY_COLUMNS,
        "columns": entries,
    }


def _column_values(rows: Sequence[Sequence[Any]], index: int) -> list[Any]:
    # A ragged result set (possible with raw SQL) must not raise here.
    return [row[index] for row in rows if index < len(row)]


def _summarize_column(column: ColumnSchema, values: list[Any]) -> dict[str, Any]:
    nulls = sum(1 for value in values if value is None)
    present = [value for value in values if value is not None]
    entry: dict[str, Any] = {"name": column.name, "null": nulls}
    if not present:
        entry["kind"] = "empty"
        return entry

    numbers = _numbers(present)
    if numbers is not None:
        entry.update(
            {
                "kind": "numeric",
                "min": _round(min(numbers)),
                "max": _round(max(numbers)),
                "mean": _round(sum(numbers) / len(numbers)),
                "sum": _round(sum(numbers)),
            }
        )
    else:
        entry.update({"kind": "other", "distinct": len({_hashable(value) for value in present})})
    return entry


def _numbers(values: list[Any]) -> list[float] | None:
    """Return floats when every non-null value is numeric; ``None`` otherwise.

    ``bool`` is explicitly excluded: ``True`` would otherwise pass the check and be
    averaged into a numeric column's statistics.
    """
    numbers: list[float] = []
    for value in values:
        if isinstance(value, bool):
            return None
        if isinstance(value, int | float | Decimal):
            numbers.append(float(value))
        else:
            return None
    return numbers


def _hashable(value: Any) -> Any:
    try:
        hash(value)
    except TypeError:
        return repr(value)
    return value


def _round(value: float) -> float:
    return round(value, _PRECISION)
