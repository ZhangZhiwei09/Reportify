"""Logical backup: schema from Alembic, data via COPY, files via tar (M38).

Why not ``pg_dump``: the operator's host may have no PostgreSQL client (this repo is
developed on Windows against a container), and CI only guarantees the server. The
schema is already owned by the Alembic chain — reversible and tested — so a backup
only has to carry the rows. ``COPY ... FORMAT csv`` with an explicit ``NULL '\\N'``
marker keeps ``NULL`` and the empty string distinguishable.

Usage (repo root):

    uv run python -m scripts.backup --out backups --keep 7

Restore with ``python -m scripts.restore <backup dir> --yes``.
"""

from __future__ import annotations

import argparse
import asyncio
import io
import os
import shutil
import tarfile
from pathlib import Path
from typing import Any

import asyncpg

from scripts import backup_lib

NULL_MARKER = "\\N"


def asyncpg_dsn(dsn: str) -> str:
    """SQLAlchemy URLs carry a driver suffix asyncpg does not understand."""
    return dsn.replace("postgresql+asyncpg://", "postgresql://", 1)


async def list_tables(conn: asyncpg.Connection) -> list[str]:
    rows = await conn.fetch(
        "SELECT table_name FROM information_schema.tables "
        "WHERE table_schema = 'public' AND table_type = 'BASE TABLE' "
        "AND table_name <> 'alembic_version' ORDER BY table_name"
    )
    return [row["table_name"] for row in rows]


async def alembic_revision(conn: asyncpg.Connection) -> str:
    revision = await conn.fetchval("SELECT version_num FROM alembic_version")
    if revision is None:
        raise ValueError("target database has no alembic_version row; run the migrations first")
    return str(revision)


async def dump_table(conn: asyncpg.Connection, table: str, path: Path) -> int:
    """Write one table as CSV and return its row count."""
    rows = int(await conn.fetchval(f'SELECT count(*) FROM "public"."{table}"'))
    buffer = io.BytesIO()
    await conn.copy_from_query(
        f'SELECT * FROM "public"."{table}"',
        output=buffer,
        format="csv",
        header=True,
        null=NULL_MARKER,
    )
    await asyncio.to_thread(path.write_bytes, buffer.getvalue())
    return rows


def archive_files(
    workspace_dir: Path, reports_dir: Path, destination: Path
) -> dict[str, Any] | None:
    members = [path for path in (workspace_dir, reports_dir) if path.exists()]
    if not members:
        return None
    with tarfile.open(destination, "w:gz") as tar:
        for path in members:
            tar.add(path, arcname=path.name)
    return {
        "name": destination.name,
        "bytes": destination.stat().st_size,
        "sha256": backup_lib.sha256_file(destination),
    }


async def create_backup(
    *,
    dsn: str,
    out_dir: Path,
    keep: int = 7,
    workspace_dir: Path = Path("workspace"),
    reports_dir: Path = Path("reports"),
    dry_run: bool = False,
    skip_files: bool = False,
) -> Path | None:
    out_dir = Path(out_dir)
    target = out_dir / backup_lib.backup_name()
    if dry_run:
        print(
            f"[dry-run] would write {target} ({keep} kept, files={'no' if skip_files else 'yes'})"
        )
        return None

    (target / backup_lib.DB_DIR).mkdir(parents=True, exist_ok=True)
    conn = await asyncpg.connect(asyncpg_dsn(dsn))
    try:
        revision = await alembic_revision(conn)
        tables = await list_tables(conn)
        entries: dict[str, dict[str, Any]] = {}
        for table in tables:
            rows = await dump_table(conn, table, target / backup_lib.DB_DIR / f"{table}.csv")
            entries[table] = backup_lib.table_entry(
                target / backup_lib.DB_DIR / f"{table}.csv", rows
            )
    finally:
        await conn.close()

    files = (
        None
        if skip_files
        else archive_files(
            Path(workspace_dir), Path(reports_dir), target / backup_lib.FILES_ARCHIVE
        )
    )
    manifest = backup_lib.build_manifest(
        alembic_revision=revision,
        tables=entries,
        files=files,
        app_env=os.environ.get("REPORTIFY_APP_ENV"),
    )
    backup_lib.write_manifest(target / backup_lib.MANIFEST_NAME, manifest)

    victims = backup_lib.retention_victims(
        [path for path in out_dir.iterdir() if path.name.startswith("reportify-")],
        keep,
    )
    for victim in victims:
        shutil.rmtree(victim, ignore_errors=True)

    total_rows = sum(entry["rows"] for entry in entries.values())
    print(
        f"backup: {target} · revision {revision} · {len(entries)} tables · {total_rows} rows"
        + (f" · files {files['bytes']} bytes" if files else "")
        + (f" · pruned {len(victims)}" if victims else "")
    )
    return target


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Logical backup of Reportify data and files.")
    parser.add_argument("--out", default="backups", help="directory that holds the backups")
    parser.add_argument("--keep", type=int, default=7, help="how many backups to keep")
    parser.add_argument("--database-url", default=os.environ.get("REPORTIFY_DATABASE_URL"))
    parser.add_argument("--workspace-dir", default="workspace")
    parser.add_argument("--reports-dir", default="reports")
    parser.add_argument("--skip-files", action="store_true", help="skip workspace/reports")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    if not args.database_url:
        parser.error("REPORTIFY_DATABASE_URL is not set and --database-url was not given")

    asyncio.run(
        create_backup(
            dsn=args.database_url,
            out_dir=Path(args.out),
            keep=args.keep,
            workspace_dir=Path(args.workspace_dir),
            reports_dir=Path(args.reports_dir),
            dry_run=args.dry_run,
            skip_files=args.skip_files,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
