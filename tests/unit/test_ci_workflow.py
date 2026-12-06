"""CI contract: the workflow keeps running what M19 promises (09 §8).

GitHub Actions cannot run locally, so these tests pin the properties that make the
remote run meaningful — triggers, least privilege, service containers, the exact
commands — plus the uv pin shared with the Dockerfile.
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"))
DOCKERFILE = (ROOT / "Dockerfile").read_text(encoding="utf-8")
PYPROJECT = (ROOT / "pyproject.toml").read_text(encoding="utf-8")


def _triggers() -> dict:
    # PyYAML follows YAML 1.1, where a bare `on:` key is the boolean True.
    return WORKFLOW.get("on") or WORKFLOW.get(True) or {}


def _job_steps(name: str) -> list[dict]:
    return WORKFLOW["jobs"][name]["steps"]


def _run_scripts(name: str) -> list[str]:
    return [step["run"] for step in _job_steps(name) if "run" in step]


def _actions(name: str) -> list[str]:
    return [step["uses"] for step in _job_steps(name) if "uses" in step]


def test_workflow_triggers_on_main_and_pull_requests() -> None:
    triggers = _triggers()
    assert set(triggers) == {"push", "pull_request", "workflow_dispatch"}
    assert triggers["push"]["branches"] == ["main"]


def test_workflow_has_least_privilege() -> None:
    assert WORKFLOW["permissions"] == {"contents": "read"}
    assert "secrets." not in yaml.safe_dump(WORKFLOW)


def test_superseded_runs_are_cancelled() -> None:
    concurrency = WORKFLOW["concurrency"]
    assert concurrency["cancel-in-progress"] is True
    assert "github.ref" in concurrency["group"]


def test_jobs_are_pinned_and_bounded() -> None:
    jobs = WORKFLOW["jobs"]
    assert set(jobs) == {"lint", "test", "image", "e2e"}
    for name, job in jobs.items():
        assert job["runs-on"] == "ubuntu-24.04", name
        assert job["timeout-minutes"] > 0, name
        for action in _actions(name):
            assert re.fullmatch(r"[\w.-]+/[\w.-]+@v\d+(\.\d+){0,2}", action), action


def test_every_job_installs_from_the_lockfile() -> None:
    for name in ("lint", "test"):
        scripts = _run_scripts(name)
        assert "uv sync --frozen" in scripts, name
        assert any(script.startswith("uv run --no-sync ") for script in scripts), name


def test_lint_job_runs_ruff() -> None:
    scripts = _run_scripts("lint")
    assert any("ruff check ." in script for script in scripts)
    assert any("ruff format --check ." in script for script in scripts)


def test_test_job_provisions_postgres_and_redis() -> None:
    services = WORKFLOW["jobs"]["test"]["services"]
    assert services["postgres"]["image"] == "postgres:16"
    assert services["redis"]["image"] == "redis:7"
    assert "pg_isready" in " ".join(services["postgres"]["options"].split())
    assert "redis-cli ping" in " ".join(services["redis"]["options"].split())
    for name, service in services.items():
        assert service["ports"], name


def test_test_job_points_the_suite_at_the_services() -> None:
    env = WORKFLOW["jobs"]["test"]["env"]
    assert "127.0.0.1:5432/reportify" in env["REPORTIFY_TEST_DATABASE_URL"]
    assert env["REPORTIFY_TEST_REDIS_URL"].startswith("redis://127.0.0.1:6379/")


def test_test_job_runs_the_full_suite() -> None:
    scripts = _run_scripts("test")
    assert any("pytest" in script for script in scripts)
    assert all(step.get("continue-on-error") is not True for step in _job_steps("test"))


def test_test_job_measures_coverage() -> None:
    scripts = _run_scripts("test")
    assert any("--cov=reportify" in script for script in scripts), "coverage is never collected"


def test_test_job_enforces_the_coverage_gate() -> None:
    scripts = _run_scripts("test")
    gate = next((script for script in scripts if "coverage report" in script), None)
    assert gate is not None, "09 §8 sets a 70% target; nothing fails the build when it slips"
    assert "--fail-under=70" in gate
    # The gate must cover the modules the document names, not just some of them.
    for scope in ("core/ssrf.py", "modules/security/", "modules/runtime/", "query_builder.py"):
        assert scope in gate, f"coverage gate ignores {scope}"


def test_uv_pin_matches_the_dockerfile() -> None:
    match = re.search(r"uv==([0-9][0-9.]*)", DOCKERFILE)
    assert match is not None
    assert WORKFLOW["env"]["UV_VERSION"] == match.group(1)
    assert 'requires-python = ">=3.12"' in PYPROJECT
    assert WORKFLOW["env"]["PYTHON_VERSION"] == "3.12"


def test_image_job_builds_and_smokes_the_stack() -> None:
    scripts = "\n".join(_run_scripts("image"))
    assert "docker compose build" in scripts
    assert "docker compose up -d" in scripts
    assert "/api/v1/ready" in scripts
    assert "docker compose logs" in scripts
    cleanup = [step for step in _job_steps("image") if "down -v" in step.get("run", "")]
    assert cleanup, "the image job must tear the stack down"
    assert cleanup[0].get("if") == "always()"


def test_e2e_job_installs_a_browser_and_runs_marked_tests() -> None:
    scripts = "\n".join(_run_scripts("e2e"))
    assert "playwright install" in scripts
    assert "chromium" in scripts
    assert "pytest -m e2e tests/e2e" in scripts
    env = WORKFLOW["jobs"]["e2e"]["env"]
    assert "127.0.0.1:5432/reportify" in env["REPORTIFY_TEST_DATABASE_URL"]
    assert env["REPORTIFY_TEST_REDIS_URL"].startswith("redis://127.0.0.1:6379/")


def test_e2e_job_caches_the_browser_download() -> None:
    cache = next(
        step for step in _job_steps("e2e") if str(step.get("uses", "")).startswith("actions/cache")
    )
    options = cache["with"]
    assert options["path"] == "~/.cache/ms-playwright"
    assert "hashFiles('uv.lock')" in options["key"]
    assert options["restore-keys"] == "playwright-"


def test_pull_request_template_requests_spec_and_evidence() -> None:
    template = (ROOT / ".github" / "PULL_REQUEST_TEMPLATE.md").read_text(encoding="utf-8")
    for section in ("## 变更", "## Spec", "## 验证", "## 风险与回滚"):
        assert section in template, section
