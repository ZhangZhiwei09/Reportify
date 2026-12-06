"""Launch a real uvicorn app with a scripted model for browser E2E (M28).

The console needs a configured agent to start runs; this launcher injects the
deterministic test model so the browser tests never call a real LLM. Connection
details come from ``E2E_*`` environment variables set by the pytest fixture.
"""

from __future__ import annotations

import os

import uvicorn

from reportify.api.app import create_app
from reportify.core.config import Settings
from tests.support import scripted_model


def main() -> None:
    settings = Settings(
        _env_file=None,
        app_env="test",
        database_url=os.environ["E2E_DATABASE_URL"],
        secret_key="e2e-secret",
        workspace_dir="examples/workspace",
        reports_dir=os.environ.get("E2E_REPORTS_DIR", "reports/e2e"),
        scheduler_enabled=False,
        maintenance_enabled=False,
        memory_enabled=False,
    )
    app = create_app(settings, model=scripted_model([]))
    uvicorn.run(
        app,
        host="127.0.0.1",
        port=int(os.environ["E2E_PORT"]),
        log_level="warning",
    )


if __name__ == "__main__":
    main()
