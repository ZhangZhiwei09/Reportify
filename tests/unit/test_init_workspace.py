"""The workspace initializer produces files the loader accepts (M39, B10)."""

from __future__ import annotations

from pathlib import Path

from scripts.init_workspace import init_workspace

from reportify.modules.workspace.loader import WorkspaceLoader


def test_generated_workspace_loads_without_warnings(tmp_path: Path) -> None:
    written = init_workspace(root=tmp_path)

    assert "skills/sales-overview/SKILL.md" in written
    loader = WorkspaceLoader(tmp_path)
    snapshot = loader.load()

    assert snapshot.soul and snapshot.user and snapshot.agents
    assert [skill.name for skill in snapshot.skills] == ["sales-overview"]
    assert [template.name for template in snapshot.templates] == ["default"]
    assert snapshot.warnings == []


def test_generated_skill_declares_its_metadata(tmp_path: Path) -> None:
    init_workspace(root=tmp_path)

    skill = WorkspaceLoader(tmp_path).load().skills[0]

    assert skill.version == 1
    assert "销售额" in skill.description
    assert skill.applies_to == ["analysis"]


def test_dry_run_writes_nothing(tmp_path: Path) -> None:
    written = init_workspace(root=tmp_path, dry_run=True)

    assert written
    assert list(tmp_path.iterdir()) == []


def test_existing_files_are_kept_unless_forced(tmp_path: Path) -> None:
    soul = tmp_path / "SOUL.md"
    soul.parent.mkdir(parents=True, exist_ok=True)
    soul.write_text("mine", encoding="utf-8")

    init_workspace(root=tmp_path)
    assert soul.read_text(encoding="utf-8") == "mine"

    init_workspace(root=tmp_path, force=True)
    assert soul.read_text(encoding="utf-8") != "mine"


def test_second_run_is_a_no_op(tmp_path: Path) -> None:
    init_workspace(root=tmp_path)

    assert init_workspace(root=tmp_path) == []
