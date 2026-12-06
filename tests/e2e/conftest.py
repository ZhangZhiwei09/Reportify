"""Browser E2E fixtures: database, live server and Chromium (M28)."""

from __future__ import annotations

import asyncio
import os
import socket
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from urllib.error import URLError
from urllib.request import urlopen

import pytest
from playwright.sync_api import Browser, sync_playwright

REPO_ROOT = Path(__file__).resolve().parents[2]
DATABASE_URL = os.getenv("REPORTIFY_TEST_DATABASE_URL")

TRUNCATE_TABLES = (
    "conversation, analysis_task, task_run, run_event, message, tool_call_audit, "
    "report_ref, tool_definition, tool_grant, dataset_snapshot, table_metadata, "
    "column_metadata, data_source, secret, workspace_audit, schedule, memory, notification"
)


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@pytest.fixture(scope="session")
def database_url() -> str:
    if not DATABASE_URL:
        pytest.skip("REPORTIFY_TEST_DATABASE_URL is not set")

    from alembic import command
    from alembic.config import Config
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine

    # Alembic's env.py reads Settings from the environment.
    previous_url = os.environ.get("REPORTIFY_DATABASE_URL")
    previous_key = os.environ.get("REPORTIFY_SECRET_KEY")
    os.environ["REPORTIFY_DATABASE_URL"] = DATABASE_URL
    os.environ["REPORTIFY_SECRET_KEY"] = "e2e-secret"

    config = Config(str(REPO_ROOT / "alembic.ini"))
    config.set_main_option(
        "script_location",
        str(REPO_ROOT / "src" / "reportify" / "db" / "migrations"),
    )

    async def _truncate() -> None:
        engine = create_async_engine(DATABASE_URL)
        try:
            async with engine.begin() as connection:
                await connection.execute(
                    text(f"TRUNCATE {TRUNCATE_TABLES} RESTART IDENTITY CASCADE")
                )
        finally:
            await engine.dispose()

    def _prepare() -> None:
        # Alembic's env.py and our cleanup both need a loop of their own;
        # pytest-asyncio already runs one in this thread, so use a worker.
        command.upgrade(config, "head")
        asyncio.run(_truncate())

    with ThreadPoolExecutor(max_workers=1) as pool:
        pool.submit(_prepare).result()
    yield DATABASE_URL

    if previous_url is None:
        os.environ.pop("REPORTIFY_DATABASE_URL", None)
    else:
        os.environ["REPORTIFY_DATABASE_URL"] = previous_url
    if previous_key is None:
        os.environ.pop("REPORTIFY_SECRET_KEY", None)
    else:
        os.environ["REPORTIFY_SECRET_KEY"] = previous_key


@pytest.fixture(scope="session")
def live_server(database_url: str, tmp_path_factory: pytest.TempPathFactory) -> str:
    port = _free_port()
    env = dict(os.environ)
    env.update(
        {
            "E2E_PORT": str(port),
            "E2E_DATABASE_URL": database_url,
            "E2E_REPORTS_DIR": str(tmp_path_factory.mktemp("e2e-reports")),
            "PYTHONPATH": str(REPO_ROOT),
        }
    )
    process = subprocess.Popen(
        [sys.executable, "-m", "tests.e2e.app_server"],
        cwd=str(REPO_ROOT),
        env=env,
    )
    base_url = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 30
    healthy = False
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"e2e server exited with {process.returncode}")
        try:
            with urlopen(f"{base_url}/api/v1/health", timeout=1) as response:
                if response.status == 200:
                    healthy = True
                    break
        except (URLError, OSError):
            time.sleep(0.1)
    if not healthy:
        process.terminate()
        raise RuntimeError("e2e server did not become healthy within 30s")
    yield base_url
    process.terminate()
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()


@pytest.fixture(scope="session")
def browser() -> Browser:
    playwright = sync_playwright().start()
    instance = playwright.chromium.launch()
    yield instance
    instance.close()
    playwright.stop()


@pytest.fixture
def console(browser: Browser, live_server: str) -> SimpleNamespace:
    context = browser.new_context(base_url=live_server)
    page = context.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    yield SimpleNamespace(page=page, errors=errors)
    context.close()
