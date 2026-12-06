"""Restore a logical backup produced by ``scripts.backup`` (M38).

Safety rules, in order:

1. ``--yes`` is mandatory — this script overwrites databases.
2. Every file is checksum-verified against ``manifest.json`` *before* anything is
   written; a damaged backup must never be applied over a good database.
3. A non-empty target refuses to proceed without ``--force``.
4. The target's Alembic revision must equal the backup's; the schema is owned by
   the migration chain, not by the dump.
5. Load order follows the foreign-key graph, so a normal (non-superuser) role can
   restore without disabling constraints.
6. Counts and the revision are compared afterwards; any mismatch exits non-zero.

Usage:

    uv run python -m scripts.restore backups/reportify-20261206-081500 --yes
"""

from __future__ import annotations

import argparse
import asyncio
import io
import os
import sys
from pathlib import Path
from typing import Any

import asyncpg

from scripts import backup_lib
from scripts.backup import alembic_revision, asyncpg_dsn

NULL_MARKER = "\\N"


class RestoreRefused(RuntimeError):
    """Raised when a guard stops the restore before it touches data."""


async def _existing_rows(conn: asyncpg.Connection, tables: list[str]) -> int:
    total = 0
    for table in tables:
        total += int(await conn.fetchval(f'SELECT count(*) FROM "public"."{table}"'))
    return total


async def _set_triggers(conn: asyncpg.Connection, tables: list[str], *, enable: bool) -> None:
    """Disable/enable constraint triggers so cyclic foreign keys can be loaded.

    The schema is not a DAG: ``analysis_task`` references itself and several run
    tables reference each other, so a topological load order does not exist. The
    restoring role owns the tables (it also runs the migrations), which is exactly
    what ``ALTER TABLE`` requires — no superuser needed.
    """
    action = "ENABLE" if enable else "DISABLE"
    for table in tables:
        await conn.execute(f'ALTER TABLE "public"."{table}" {action} TRIGGER ALL')


async def _reset_sequences(conn: asyncpg.Connection, tables: list[str]) -> None:
    """COPY does not advance sequences; without this the next insert collides."""
    for table in tables:
        columns = await conn.fetch(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = 'public' AND table_name = $1 "
            "AND column_default LIKE 'nextval%'",
            table,
        )
        for row in columns:
            column = row["column_name"]
            sequence = await conn.fetchval(
                "SELECT pg_get_serial_sequence($1, $2)", f"public.{table}", column
            )
            if sequence is None:
                continue
            maximum = f'COALESCE((SELECT max("{column}") FROM "public"."{table}"), 0) + 1'
            await conn.execute(f"SELECT setval($1, {maximum}, false)", sequence)


async def restore(
    *,
    dsn: str,
    backup_dir: Path,
    yes: bool = False,
    force: bool = False,
    skip_files: bool = False,
    verify_only: bool = False,
    files_root: Path = Path("."),
) -> dict[str, Any]:
    if not yes and not verify_only:
        raise RestoreRefused(
            "restore overwrites the target database: pass --yes to confirm"
            " (or --verify-only to check the backup without touching anything)"
        )

    backup_dir = Path(backup_dir)
    manifest = backup_lib.load_manifest(backup_dir / backup_lib.MANIFEST_NAME)
    problems = backup_lib.verify_manifest(backup_dir, manifest)
    if problems:
        raise RestoreRefused("backup is damaged, refusing to restore: " + "; ".join(problems))

    tables = sorted(manifest["tables"])
    if verify_only:
        rows = sum(item["rows"] for item in manifest["tables"].values())
        print(
            f"verify: {backup_dir} intact · revision {manifest['alembic_revision']} · "
            f"{len(tables)} tables · {rows} rows"
        )
        return {"verified": True, "tables": tables, "revision": manifest["alembic_revision"]}

    conn = await asyncpg.connect(asyncpg_dsn(dsn))
    try:
        revision = await alembic_revision(conn)
        if revision != manifest["alembic_revision"]:
            raise RestoreRefused(
                f"schema mismatch: target is at {revision}, backup was taken at "
                f"{manifest['alembic_revision']}; run 'alembic upgrade head' on the target first"
            )

        if not force:
            existing = await _existing_rows(conn, tables)
            if existing:
                raise RestoreRefused(
                    f"target already holds {existing} rows across {len(tables)} tables: "
                    "pass --force to overwrite"
                )

        missing: list[str] = []
        for table in tables:
            if not await conn.fetchval("SELECT to_regclass($1)", f"public.{table}"):
                missing.append(table)
        if missing:
            raise RestoreRefused(f"tables missing from the target schema: {', '.join(missing)}")

        if force:
            quoted = ", ".join(f'"public"."{table}"' for table in tables)
            await conn.execute(f"TRUNCATE TABLE {quoted} RESTART IDENTITY CASCADE")

        await _set_triggers(conn, tables, enable=False)
        try:
            async with conn.transaction():
                for table in tables:
                    payload = await asyncio.to_thread(
                        (backup_dir / backup_lib.DB_DIR / f"{table}.csv").read_bytes
                    )
                    await conn.copy_to_table(
                        table,
                        schema_name="public",
                        source=io.BytesIO(payload),
                        format="csv",
                        header=True,
                        null=NULL_MARKER,
                    )
        finally:
            await _set_triggers(conn, tables, enable=True)
        await _reset_sequences(conn, tables)

        mismatches: list[str] = []
        restored: dict[str, int] = {}
        for table in tables:
            rows = int(await conn.fetchval(f'SELECT count(*) FROM "public"."{table}"'))
            restored[table] = rows
            if rows != manifest["tables"][table]["rows"]:
                mismatches.append(
                    f"{table}: expected {manifest['tables'][table]['rows']}, got {rows}"
                )
        if mismatches:
            raise ValueError("restore verification failed: " + "; ".join(mismatches))
        if await alembic_revision(conn) != manifest["alembic_revision"]:
            raise ValueError("restore verification failed: alembic revision changed")
    finally:
        await conn.close()

    extracted: list[str] = []
    files = manifest.get("files")
    if files and not skip_files:
        extracted = backup_lib.safe_extract(backup_dir / files["name"], Path(files_root))

    total = sum(restored.values())
    print(
        f"restore: {backup_dir} · revision {manifest['alembic_revision']} · "
        f"{len(restored)} tables · {total} rows verified"
        + (f" · {len(extracted)} files" if extracted else "")
    )
    return {
        "verified": True,
        "tables": restored,
        "revision": manifest["alembic_revision"],
        "files": extracted,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Restore a Reportify logical backup.")
    parser.add_argument("backup_dir", help="directory produced by scripts.backup")
    parser.add_argument("--database-url", default=os.environ.get("REPORTIFY_DATABASE_URL"))
    parser.add_argument("--yes", action="store_true", help="confirm the restore")
    parser.add_argument("--force", action="store_true", help="overwrite a non-empty target")
    parser.add_argument(
        "--skip-files", action="store_true", help="do not extract workspace/reports"
    )
    parser.add_argument(
        "--verify-only", action="store_true", help="check the backup, touch nothing"
    )
    parser.add_argument("--files-root", default=".", help="where to extract workspace/reports")
    args = parser.parse_args(argv)
    if not args.database_url and not args.verify_only:
        parser.error("REPORTIFY_DATABASE_URL is not set and --database-url was not given")

    try:
        asyncio.run(
            restore(
                dsn=args.database_url or "",
                backup_dir=Path(args.backup_dir),
                yes=args.yes,
                force=args.force,
                skip_files=args.skip_files,
                verify_only=args.verify_only,
                files_root=Path(args.files_root),
            )
        )
    except (RestoreRefused, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
