"""Shared, database-free helpers for the logical backup and restore scripts (M38).

Everything risky lives here so it can be unit-tested without a PostgreSQL server:
manifest hashing, foreign-key ordering, retention selection and archive extraction.
The scripts themselves only orchestrate.
"""

from __future__ import annotations

import hashlib
import json
import tarfile
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

MANIFEST_FORMAT = 1
MANIFEST_NAME = "manifest.json"
DB_DIR = "db"
FILES_ARCHIVE = "files.tar.gz"
CHUNK = 1024 * 1024
REQUIRED_KEYS = ("format", "created_at", "alembic_revision", "tables")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def backup_name(now: datetime | None = None) -> str:
    moment = now or datetime.now(UTC)
    return f"reportify-{moment.astimezone(UTC):%Y%m%d-%H%M%S}"


def table_entry(path: Path, rows: int) -> dict[str, Any]:
    return {"rows": rows, "bytes": path.stat().st_size, "sha256": sha256_file(path)}


def build_manifest(
    *,
    alembic_revision: str,
    tables: Mapping[str, Mapping[str, Any]],
    files: Mapping[str, Any] | None = None,
    app_env: str | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    manifest: dict[str, Any] = {
        "format": MANIFEST_FORMAT,
        "created_at": (now or datetime.now(UTC)).isoformat(),
        "alembic_revision": alembic_revision,
        "tables": dict(tables),
    }
    if files is not None:
        manifest["files"] = dict(files)
    if app_env is not None:
        manifest["app_env"] = app_env
    return manifest


def write_manifest(path: Path, manifest: Mapping[str, Any]) -> None:
    path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def load_manifest(path: Path) -> dict[str, Any]:
    """Read a manifest, failing loudly on a file that is not one."""
    if not path.is_file():
        raise ValueError(f"manifest not found: {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"manifest is not valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError("manifest must be a JSON object")
    missing = [key for key in REQUIRED_KEYS if key not in data]
    if missing:
        raise ValueError(f"manifest missing keys: {', '.join(missing)}")
    if data["format"] != MANIFEST_FORMAT:
        raise ValueError(f"unsupported manifest format: {data['format']}")
    if not isinstance(data["tables"], dict):
        raise ValueError("manifest tables must be an object")
    return data


def verify_manifest(backup_dir: Path, manifest: Mapping[str, Any]) -> list[str]:
    """Return a list of problems; an empty list means the backup is intact.

    A damaged backup is reported *before* anything is written: restoring from a
    broken archive over a good database is the worst possible failure mode.
    """
    problems: list[str] = []
    for table, entry in manifest["tables"].items():
        path = backup_dir / DB_DIR / f"{table}.csv"
        if not path.is_file():
            problems.append(f"missing table dump: {table}")
            continue
        if path.stat().st_size != entry.get("bytes"):
            problems.append(f"size mismatch: {table}")
        elif sha256_file(path) != entry.get("sha256"):
            problems.append(f"checksum mismatch: {table}")

    files = manifest.get("files")
    if files:
        archive = backup_dir / files.get("name", FILES_ARCHIVE)
        if not archive.is_file():
            problems.append("missing files archive")
        elif sha256_file(archive) != files.get("sha256"):
            problems.append("checksum mismatch: files archive")
    return problems


def retention_victims(existing: Iterable[Path], keep: int) -> list[Path]:
    """Oldest backup directories beyond ``keep``, safe to delete."""
    ordered = sorted((path for path in existing if path.is_dir()), key=lambda path: path.name)
    if keep <= 0:
        return ordered
    return ordered[:-keep]


def table_order(edges: Mapping[str, set[str]]) -> list[str]:
    """Parents before children; deterministic; raises on a foreign-key cycle.

    Kept for tooling that needs a load order on a *acyclic* schema. The Reportify
    schema is not acyclic — ``analysis_task`` references itself and several run
    tables reference each other — so the restore path does not use this and
    disables constraint triggers instead.
    """
    nodes = set(edges)
    for parents in edges.values():
        nodes.update(parents)

    pending = {
        node: {parent for parent in edges.get(node, set()) if parent in nodes} for node in nodes
    }
    ordered: list[str] = []
    while pending:
        ready = sorted(node for node, parents in pending.items() if not parents)
        if not ready:
            raise ValueError(f"foreign-key cycle among: {', '.join(sorted(pending))}")
        for node in ready:
            ordered.append(node)
            pending.pop(node)
        for parents in pending.values():
            parents.difference_update(ready)
    return ordered


def safe_extract(archive: Path, target_root: Path) -> list[str]:
    """Extract a tarball, refusing absolute paths and ``..`` escapes."""
    root = target_root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    extracted: list[str] = []
    with tarfile.open(archive, "r:gz") as tar:
        for member in tar.getmembers():
            if member.name.startswith("/") or ".." in Path(member.name).parts:
                raise ValueError(f"unsafe archive member: {member.name}")
            destination = (root / member.name).resolve()
            if not destination.is_relative_to(root):
                raise ValueError(f"archive member escapes target: {member.name}")
        tar.extractall(path=root, filter="data")
        extracted = [member.name for member in tar.getmembers() if member.isfile()]
    return extracted
