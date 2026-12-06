from __future__ import annotations

from reportify.modules.connectors.profiling import ProfilingService


async def test_none_mode_redacts_every_column(
    metadata_service,
    session_factory,
    registry,
    data_source,
    sample_schema: str,
) -> None:
    """M37: the conservative mode drops values even for innocent-looking columns."""
    await metadata_service.sync(data_source.id)
    service = ProfilingService(session_factory, registry, mode="none")

    result = await service.profile(data_source.id, f"{sample_schema}.events", sample_size=20)

    assert result.columns
    for column in result.columns:
        assert column.sensitive is True, column.name
        assert column.sample_values == [], column.name
        assert column.top_values == [], column.name
        assert column.mean is None, column.name


async def test_default_mode_keeps_business_columns_usable(
    metadata_service,
    profiling_service,
    data_source,
    sample_schema: str,
) -> None:
    """Redaction must not starve the model of values it legitimately needs."""
    await metadata_service.sync(data_source.id)

    result = await profiling_service.profile(
        data_source.id,
        f"{sample_schema}.events",
        sample_size=20,
    )

    status = next(column for column in result.columns if column.name == "status")
    assert status.sensitive is False
    assert status.sample_values
    duration = next(column for column in result.columns if column.name == "duration")
    assert duration.sensitive is False
    assert duration.mean is not None


async def test_profile_writes_stats(
    metadata_service,
    profiling_service,
    data_source,
    sample_schema: str,
) -> None:
    await metadata_service.sync(data_source.id)

    result = await profiling_service.profile(
        data_source.id,
        f"{sample_schema}.events",
        sample_size=10,
    )

    assert result.sampled_rows == 10
    assert result.lineage.snapshot_id is not None

    duration = next(column for column in result.columns if column.name == "duration")
    assert duration.normalized_type == "numeric"
    assert duration.mean is not None
    assert duration.std is not None

    note = next(column for column in result.columns if column.name == "note")
    assert note.null_ratio > 0

    view = await metadata_service.get_table(
        data_source.id,
        f"{sample_schema}.events",
    )
    duration_view = next(column for column in view.columns if column.column_name == "duration")
    assert duration_view.profile_version == 1
    assert duration_view.stats["mean"] is not None
