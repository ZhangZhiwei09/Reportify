"""M43: temporal filter values must reach asyncpg as date/datetime objects."""

from __future__ import annotations

from datetime import date, datetime

from reportify.modules.connectors.postgres import _Catalog, _coerce_temporal_values
from reportify.modules.connectors.schemas import ColumnSchema, Filter, QuerySpec, TimeRange


def _catalog() -> _Catalog:
    columns = {
        ("public.events", "event_date"): ColumnSchema(
            name="event_date",
            native_type="date",
            normalized_type="temporal",
            nullable=False,
        ),
        ("public.events", "created_at"): ColumnSchema(
            name="created_at",
            native_type="timestamp with time zone",
            normalized_type="temporal",
            nullable=False,
        ),
        ("public.events", "channel"): ColumnSchema(
            name="channel",
            native_type="text",
            normalized_type="text",
            nullable=False,
        ),
    }
    return _Catalog(allowlist={}, table_ids={}, columns=columns)


def _spec(**kwargs: object) -> QuerySpec:
    return QuerySpec(table="public.events", columns=[{"name": "channel"}], **kwargs)  # type: ignore[arg-type]


def test_date_column_accepts_iso_string() -> None:
    spec = _spec(filters=[Filter(column="event_date", op="gte", value="2026-11-01")])

    coerced = _coerce_temporal_values(spec, _catalog())

    assert coerced.filters[0].value == date(2026, 11, 1)
    assert isinstance(coerced.filters[0].value, date)
    # The original spec is left untouched.
    assert spec.filters[0].value == "2026-11-01"


def test_timestamp_column_keeps_datetime() -> None:
    spec = _spec(filters=[Filter(column="created_at", op="lt", value="2026-11-01T08:00:00")])

    coerced = _coerce_temporal_values(spec, _catalog())

    assert coerced.filters[0].value == datetime(2026, 11, 1, 8, 0)
    assert not isinstance(coerced.filters[0].value, date) or isinstance(
        coerced.filters[0].value, datetime
    )


def test_text_column_with_date_like_value_is_untouched() -> None:
    spec = _spec(filters=[Filter(column="channel", op="eq", value="2026-11-01")])

    coerced = _coerce_temporal_values(spec, _catalog())

    assert coerced is spec
    assert coerced.filters[0].value == "2026-11-01"


def test_list_values_are_coerced_elementwise() -> None:
    spec = _spec(
        filters=[
            Filter(column="event_date", op="between", value=["2026-09-01", "2026-09-30"]),
            Filter(column="event_date", op="in", value=["2026-11-01", "2026-11-02"]),
        ]
    )

    coerced = _coerce_temporal_values(spec, _catalog())

    assert coerced.filters[0].value == [date(2026, 9, 1), date(2026, 9, 30)]
    assert coerced.filters[1].value == [date(2026, 11, 1), date(2026, 11, 2)]


def test_time_range_datetime_becomes_date_for_date_column() -> None:
    spec = _spec(
        time_range=TimeRange(
            column="event_date",
            start=datetime(2026, 11, 1, 0, 0),
            end=datetime(2026, 12, 1, 0, 0),
        )
    )

    coerced = _coerce_temporal_values(spec, _catalog())

    assert coerced.time_range is not None
    assert coerced.time_range.start == date(2026, 11, 1)
    assert coerced.time_range.end == date(2026, 12, 1)


def test_unparseable_temporal_value_is_left_for_the_database() -> None:
    spec = _spec(filters=[Filter(column="event_date", op="eq", value="not-a-date")])

    coerced = _coerce_temporal_values(spec, _catalog())

    assert coerced is spec
    assert coerced.filters[0].value == "not-a-date"


def test_unknown_column_is_not_coerced() -> None:
    spec = _spec(filters=[Filter(column="missing", op="eq", value="2026-11-01")])

    coerced = _coerce_temporal_values(spec, _catalog())

    assert coerced is spec
