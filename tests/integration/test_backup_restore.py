"""Backup and restore roundtrip against real PostgreSQL (M38).

The drill is deliberately end to end: dump the live test database, create an empty
scratch database, migrate it, restore into it, and compare every table's row count
with the manifest. A backup that has never been restored is not a backup.
"""

from __future__ import annotations

import asyncio
import os
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from scripts import backup_lib
from scripts.backup import create_backup
from scripts.restore import RestoreRefused, restore
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine

from reportify.core.config import get_settings

REPO_ROOT = Path(__file__).resolve().parents[2]
TEST_DATABASE_URL = os.getenv("REPORTIFY_TEST_DATABASE_URL")
PROBE_DATABASE = "reportify_restore_probe"

pytestmark = pytest.mark.skipif(
    not TEST_DATABASE_URL,
    reason="REPORTIFY_TEST_DATABASE_URL is not set",
)


async def test_backup_and_restore_roundtrip(
    tmp_path: Path,
    database_url: str,
    data_source,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    backup_dir = await create_backup(
        dsn=database_url,
        out_dir=tmp_path / "backups",
        keep=2,
        skip_files=True,
    )
    assert backup_dir is not None
    manifest = backup_lib.load_manifest(backup_dir / backup_lib.MANIFEST_NAME)
    assert manifest["tables"]["data_source"]["rows"] >= 1

    probe_url = _probe_url()
    await asyncio.to_thread(_reset_probe_database)
    try:
        monkeypatch.setenv("REPORTIFY_DATABASE_URL", probe_url)
        get_settings.cache_clear()
        await asyncio.to_thread(_upgrade_probe)
        get_settings.cache_clear()

        summary = await restore(dsn=probe_url, backup_dir=backup_dir, yes=True, skip_files=True)

        for table, rows in summary["tables"].items():
            assert rows == manifest["tables"][table]["rows"], table
        assert summary["revision"] == manifest["alembic_revision"]
    finally:
        await asyncio.to_thread(_drop_probe_database)
        get_settings.cache_clear()


async def test_restore_refuses_without_confirmation(
    tmp_path: Path,
    database_url: str,
    data_source,
) -> None:
    backup_dir = await create_backup(
        dsn=database_url, out_dir=tmp_path / "backups", keep=1, skip_files=True
    )
    assert backup_dir is not None

    with pytest.raises(RestoreRefused, match="--yes"):
        await restore(dsn=database_url, backup_dir=backup_dir, yes=False)


async def test_restore_refuses_a_damaged_backup(
    tmp_path: Path,
    database_url: str,
    data_source,
) -> None:
    backup_dir = await create_backup(
        dsn=database_url, out_dir=tmp_path / "backups", keep=1, skip_files=True
    )
    assert backup_dir is not None
    (backup_dir / backup_lib.DB_DIR / "data_source.csv").write_text(
        "id\nnot-a-uuid\n", encoding="utf-8"
    )

    with pytest.raises(RestoreRefused, match="damaged"):
        await restore(dsn=database_url, backup_dir=backup_dir, yes=True)


async def test_verify_only_touches_nothing(
    tmp_path: Path,
    database_url: str,
    data_source,
) -> None:
    backup_dir = await create_backup(
        dsn=database_url, out_dir=tmp_path / "backups", keep=1, skip_files=True
    )
    assert backup_dir is not None

    summary = await restore(dsn="", backup_dir=backup_dir, yes=True, verify_only=True)

    assert summary["verified"] is True
    assert "data_source" in summary["tables"]


def _probe_url() -> str:
    assert TEST_DATABASE_URL is not None
    return (
        make_url(TEST_DATABASE_URL)
        .set(database=PROBE_DATABASE)
        .render_as_string(hide_password=False)
    )


def _admin_url() -> str:
    assert TEST_DATABASE_URL is not None
    return (
        make_url(TEST_DATABASE_URL).set(database="postgres").render_as_string(hide_password=False)
    )


def _reset_probe_database() -> None:
    _drop_probe_database()

    async def create() -> None:
        engine = create_async_engine(_admin_url(), isolation_level="AUTOCOMMIT")
        try:
            async with engine.connect() as connection:
                await connection.execute(text(f'CREATE DATABASE "{PROBE_DATABASE}"'))
        finally:
            await engine.dispose()

    asyncio.run(create())


def _drop_probe_database() -> None:
    async def drop() -> None:
        engine = create_async_engine(_admin_url(), isolation_level="AUTOCOMMIT")
        try:
            async with engine.connect() as connection:
                await connection.execute(
                    text(f'DROP DATABASE IF EXISTS "{PROBE_DATABASE}" WITH (FORCE)')
                )
        finally:
            await engine.dispose()

    asyncio.run(drop())


def _upgrade_probe() -> None:
    config = Config(str(REPO_ROOT / "alembic.ini"))
    config.set_main_option(
        "script_location",
        str(REPO_ROOT / "src" / "reportify" / "db" / "migrations"),
    )
    command.upgrade(config, "head")
