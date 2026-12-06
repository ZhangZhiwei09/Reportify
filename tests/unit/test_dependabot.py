"""Contract: dependabot keeps the lockfile honest without flooding review (M34).

Config files rot silently — a typo in `package-ecosystem` or a missing branch makes
dependabot stop opening PRs, and nothing fails until somebody notices the pins are
a year old. These assertions pin the parts that must not change.
"""

from __future__ import annotations

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
CONFIG = yaml.safe_load((ROOT / ".github" / "dependabot.yml").read_text(encoding="utf-8"))
UPDATES = CONFIG["updates"]
BY_ECOSYSTEM = {update["package-ecosystem"]: update for update in UPDATES}


def test_config_targets_the_ecosystems_we_actually_pin() -> None:
    assert CONFIG["version"] == 2
    assert set(BY_ECOSYSTEM) == {"uv", "github-actions", "docker"}


def test_every_update_lands_on_main_weekly() -> None:
    for name, update in BY_ECOSYSTEM.items():
        assert update["target-branch"] == "main", name
        assert update["schedule"]["interval"] == "weekly", name
        assert update["directory"] == "/", name


def test_pull_request_volume_is_bounded() -> None:
    for name, update in BY_ECOSYSTEM.items():
        limit = update["open-pull-requests-limit"]
        assert 0 < limit <= 5, f"{name} may open {limit} PRs"


def test_python_updates_are_grouped_by_dependency_type() -> None:
    groups = BY_ECOSYSTEM["uv"]["groups"]
    assert {"python-runtime", "python-dev"} <= set(groups)
    assert groups["python-runtime"]["dependency-type"] == "production"
    assert groups["python-dev"]["dependency-type"] == "development"


def test_updates_are_labelled_for_filtering() -> None:
    for name, update in BY_ECOSYSTEM.items():
        assert "dependencies" in update["labels"], name
