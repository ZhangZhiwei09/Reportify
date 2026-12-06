"""Backup helpers are testable without a database (M38)."""

from __future__ import annotations

import io
import tarfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from scripts import backup_lib
from scripts.backup import asyncpg_dsn


def _backup_dir(root: Path) -> Path:
    directory = root / "reportify-20261206-081500"
    (directory / backup_lib.DB_DIR).mkdir(parents=True)
    (directory / backup_lib.DB_DIR / "conversation.csv").write_text("id\n1\n", encoding="utf-8")
    entry = backup_lib.table_entry(directory / backup_lib.DB_DIR / "conversation.csv", 1)
    manifest = backup_lib.build_manifest(alembic_revision="0012", tables={"conversation": entry})
    backup_lib.write_manifest(directory / backup_lib.MANIFEST_NAME, manifest)
    return directory


def test_manifest_roundtrip(tmp_path: Path) -> None:
    directory = _backup_dir(tmp_path)

    manifest = backup_lib.load_manifest(directory / backup_lib.MANIFEST_NAME)

    assert manifest["alembic_revision"] == "0012"
    assert manifest["tables"]["conversation"]["rows"] == 1
    assert backup_lib.verify_manifest(directory, manifest) == []


def test_load_manifest_rejects_wrong_shape(tmp_path: Path) -> None:
    path = tmp_path / "manifest.json"
    path.write_text('{"format": 1}', encoding="utf-8")

    with pytest.raises(ValueError, match="missing keys"):
        backup_lib.load_manifest(path)

    path.write_text("not json", encoding="utf-8")
    with pytest.raises(ValueError, match="not valid JSON"):
        backup_lib.load_manifest(path)

    with pytest.raises(ValueError, match="not found"):
        backup_lib.load_manifest(tmp_path / "absent.json")


def test_tampered_dump_is_detected(tmp_path: Path) -> None:
    directory = _backup_dir(tmp_path)
    manifest = backup_lib.load_manifest(directory / backup_lib.MANIFEST_NAME)
    (directory / backup_lib.DB_DIR / "conversation.csv").write_text("id\n2\n", encoding="utf-8")

    problems = backup_lib.verify_manifest(directory, manifest)

    assert any("conversation" in problem for problem in problems)


def test_missing_dump_is_detected(tmp_path: Path) -> None:
    directory = _backup_dir(tmp_path)
    manifest = backup_lib.load_manifest(directory / backup_lib.MANIFEST_NAME)
    (directory / backup_lib.DB_DIR / "conversation.csv").unlink()

    assert backup_lib.verify_manifest(directory, manifest) == ["missing table dump: conversation"]


def test_retention_keeps_the_newest(tmp_path: Path) -> None:
    for index in range(5):
        (tmp_path / f"reportify-2026120{index}-000000").mkdir()

    victims = backup_lib.retention_victims(
        [path for path in tmp_path.iterdir() if path.is_dir()], keep=2
    )

    assert [victim.name for victim in victims] == [
        "reportify-20261200-000000",
        "reportify-20261201-000000",
        "reportify-20261202-000000",
    ]


def test_retention_of_zero_prunes_everything(tmp_path: Path) -> None:
    for index in range(2):
        (tmp_path / f"reportify-2026120{index}-000000").mkdir()

    assert len(backup_lib.retention_victims(list(tmp_path.iterdir()), keep=0)) == 2


def test_table_order_puts_parents_first() -> None:
    edges = {"report_revision": {"report"}, "report": {"task_run"}, "task_run": set()}

    assert backup_lib.table_order(edges) == ["task_run", "report", "report_revision"]


def test_table_order_is_deterministic_for_independent_tables() -> None:
    edges = {"b": set(), "a": set(), "c": {"a"}}

    assert backup_lib.table_order(edges) == ["a", "b", "c"]


def test_table_order_rejects_a_cycle() -> None:
    with pytest.raises(ValueError, match="cycle"):
        backup_lib.table_order({"a": {"b"}, "b": {"a"}})


def test_safe_extract_writes_normal_members(tmp_path: Path) -> None:
    archive = tmp_path / "files.tar.gz"
    payload = io.BytesIO(b"report")
    with tarfile.open(archive, "w:gz") as tar:
        info = tarfile.TarInfo("reports/report.html")
        info.size = len(payload.getvalue())
        tar.addfile(info, payload)

    extracted = backup_lib.safe_extract(archive, tmp_path / "out")

    assert extracted == ["reports/report.html"]
    assert (tmp_path / "out" / "reports" / "report.html").read_bytes() == b"report"


@pytest.mark.parametrize("name", ["../escape.txt", "/etc/passwd"])
def test_safe_extract_refuses_escapes(tmp_path: Path, name: str) -> None:
    archive = tmp_path / "evil.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        info = tarfile.TarInfo(name)
        info.size = 1
        tar.addfile(info, io.BytesIO(b"x"))

    with pytest.raises(ValueError, match="unsafe|escapes"):
        backup_lib.safe_extract(archive, tmp_path / "out")


def test_backup_names_sort_by_time() -> None:
    early = datetime(2026, 12, 6, 8, 0, tzinfo=UTC)
    late = early + timedelta(hours=1)

    assert backup_lib.backup_name(early) < backup_lib.backup_name(late)


def test_asyncpg_dsn_strips_the_sqlalchemy_driver() -> None:
    assert asyncpg_dsn("postgresql+asyncpg://u:p@h:5432/db") == "postgresql://u:p@h:5432/db"
    assert asyncpg_dsn("postgresql://u:p@h:5432/db") == "postgresql://u:p@h:5432/db"
