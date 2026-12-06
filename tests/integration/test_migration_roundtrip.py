"""Every migration must also run backwards (09 §6, M34).

`test_migrations.py` proves `upgrade head` works; this module proves the reverse
path works too, on a throwaway database so the shared test schema is untouched.
A broken `downgrade()` is otherwise invisible until an operator needs it during an
incident — the worst possible moment to find out.
"""

from __future__ import annotations

import asyncio
import os
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine

from reportify.core.config import get_settings

REPO_ROOT = Path(__file__).resolve().parents[2]
TEST_DATABASE_URL = os.getenv("REPORTIFY_TEST_DATABASE_URL")
PROBE_DATABASE = "reportify_migration_probe"
SENTINEL_TABLE = "workspace_audit"

pytestmark = pytest.mark.skipif(
    not TEST_DATABASE_URL,
    reason="REPORTIFY_TEST_DATABASE_URL is not set",
)


def _admin_url() -> str:
    assert TEST_DATABASE_URL is not None
    url = make_url(TEST_DATABASE_URL).set(database="postgres")
    return url.render_as_string(hide_password=False)


def _probe_url() -> str:
    assert TEST_DATABASE_URL is not None
    url = make_url(TEST_DATABASE_URL).set(database=PROBE_DATABASE)
    return url.render_as_string(hide_password=False)


def _alembic_config() -> Config:
    config = Config(str(REPO_ROOT / "alembic.ini"))
    config.set_main_option(
        "script_location",
        str(REPO_ROOT / "src" / "reportify" / "db" / "migrations"),
    )
    return config


def test_downgrade_base_then_upgrade_again(monkeypatch: pytest.MonkeyPatch) -> None:
    admin_url = _admin_url()
    probe_url = _probe_url()

    asyncio.run(_reset_probe_database(admin_url))
    try:
        monkeypatch.setenv("REPORTIFY_DATABASE_URL", probe_url)
        monkeypatch.setenv("REPORTIFY_SECRET_KEY", "test-secret")
        get_settings.cache_clear()
        config = _alembic_config()

        command.upgrade(config, "head")
        applied = asyncio.run(_table_count(probe_url))
        assert applied > 0, "upgrade head created no tables"
        assert asyncio.run(_table_exists(probe_url, SENTINEL_TABLE))

        command.downgrade(config, "base")
        assert asyncio.run(_table_count(probe_url)) == 0, "downgrade base left tables behind"
        assert not asyncio.run(_table_exists(probe_url, SENTINEL_TABLE))
        assert asyncio.run(_version_rows(probe_url)) == 0

        command.upgrade(config, "head")
        assert asyncio.run(_table_count(probe_url)) == applied, "schema did not round-trip"
        assert asyncio.run(_table_exists(probe_url, SENTINEL_TABLE))
    finally:
        asyncio.run(_drop_probe_database(admin_url))
        get_settings.cache_clear()


async def _reset_probe_database(admin_url: str) -> None:
    await _drop_probe_database(admin_url)
    engine = create_async_engine(admin_url, isolation_level="AUTOCOMMIT")
    try:
        async with engine.connect() as connection:
            await connection.execute(text(f'CREATE DATABASE "{PROBE_DATABASE}"'))
    finally:
        await engine.dispose()


async def _drop_probe_database(admin_url: str) -> None:
    engine = create_async_engine(admin_url, isolation_level="AUTOCOMMIT")
    try:
        async with engine.connect() as connection:
            # FORCE (PG 13+) closes stragglers so the drop cannot hang the suite.
            await connection.execute(
                text(f'DROP DATABASE IF EXISTS "{PROBE_DATABASE}" WITH (FORCE)')
            )
    finally:
        await engine.dispose()


async def _table_count(url: str) -> int:
    """Count application tables; alembic's own bookkeeping table is not one."""
    engine = create_async_engine(url)
    try:
        async with engine.connect() as connection:
            result = await connection.execute(
                text(
                    "SELECT count(*) FROM information_schema.tables "
                    "WHERE table_schema = 'public' AND table_name <> 'alembic_version'"
                )
            )
            return int(result.scalar_one())
    finally:
        await engine.dispose()


async def _table_exists(url: str, name: str) -> bool:
    engine = create_async_engine(url)
    try:
        async with engine.connect() as connection:
            result = await connection.execute(text(f"SELECT to_regclass('public.{name}')"))
            return result.scalar() is not None
    finally:
        await engine.dispose()


async def _version_rows(url: str) -> int:
    engine = create_async_engine(url)
    try:
        async with engine.connect() as connection:
            result = await connection.execute(text("SELECT count(*) FROM alembic_version"))
            return int(result.scalar_one())
    finally:
        await engine.dispose()
