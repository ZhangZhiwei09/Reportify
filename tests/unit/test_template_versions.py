"""Templates declare a schema version; unsupported ones are refused (M40, B9)."""

from __future__ import annotations

from pathlib import Path

import yaml

from reportify.modules.workspace.loader import SUPPORTED_TEMPLATE_SCHEMA_VERSIONS, WorkspaceLoader


def _write_template(root: Path, *, name: str, schema_version: int) -> None:
    directory = root / "report-templates"
    directory.mkdir(parents=True, exist_ok=True)
    payload = {
        "name": name,
        "display_name": name,
        "schema_version": schema_version,
        "sections": [{"id": "summary", "title": "摘要"}],
    }
    (directory / f"{name}.yaml").write_text(
        yaml.safe_dump(payload, allow_unicode=True), encoding="utf-8"
    )


def test_current_version_is_accepted(tmp_path: Path) -> None:
    assert SUPPORTED_TEMPLATE_SCHEMA_VERSIONS == frozenset({1})
    _write_template(tmp_path, name="default", schema_version=1)

    snapshot = WorkspaceLoader(tmp_path).load()

    assert [template.name for template in snapshot.templates] == ["default"]
    assert snapshot.warnings == []


def test_future_version_is_skipped_with_a_clear_warning(tmp_path: Path) -> None:
    _write_template(tmp_path, name="future", schema_version=99)

    snapshot = WorkspaceLoader(tmp_path).load()

    assert snapshot.templates == []
    assert any("unsupported template schema_version: 99" in item for item in snapshot.warnings)


def test_missing_version_defaults_to_one(tmp_path: Path) -> None:
    directory = tmp_path / "report-templates"
    directory.mkdir(parents=True)
    (directory / "plain.yaml").write_text(
        yaml.safe_dump({"name": "plain", "sections": [{"id": "s", "title": "S"}]}),
        encoding="utf-8",
    )

    snapshot = WorkspaceLoader(tmp_path).load()

    assert [template.schema_version for template in snapshot.templates] == [1]


def test_non_integer_version_is_rejected(tmp_path: Path) -> None:
    directory = tmp_path / "report-templates"
    directory.mkdir(parents=True)
    (directory / "bad.yaml").write_text(
        yaml.safe_dump({"name": "bad", "schema_version": "two", "sections": [{"id": "s"}]}),
        encoding="utf-8",
    )

    snapshot = WorkspaceLoader(tmp_path).load()

    assert snapshot.templates == []
    assert any("schema_version must be an integer" in item for item in snapshot.warnings)
