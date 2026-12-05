from __future__ import annotations

import json
import os

import pytest
from fastapi.testclient import TestClient

from reportify.api.app import create_app
from reportify.api.routes.system import ready
from reportify.core.config import Settings
from reportify.core.db import create_engine


def test_health_returns_ok(settings: Settings) -> None:
    app = create_app(settings)

    with TestClient(app) as client:
        response = client.get("/api/v1/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": "0.1.0"}


def test_ready_reports_database_without_redis(settings: Settings) -> None:
    app = create_app(settings)

    with TestClient(app) as client:
        response = client.get("/api/v1/ready")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ready"
    assert body["database"] is True
    # Redis is irrelevant when the queue is disabled.
    assert "redis" not in body


async def test_ready_fails_when_queue_redis_is_unreachable(settings: Settings) -> None:
    broken = settings.model_copy(
        update={
            "queue_enabled": True,
            "redis_url": "redis://127.0.0.1:1/0",
        }
    )
    engine = create_engine(broken)
    try:
        response = await ready(engine, broken)
    finally:
        await engine.dispose()

    assert response.status_code == 503
    payload = json.loads(response.body)
    assert payload["status"] == "not_ready"
    assert payload["database"] is True
    assert payload["redis"] is False


@pytest.mark.skipif(
    not os.getenv("REPORTIFY_TEST_REDIS_URL"),
    reason="REPORTIFY_TEST_REDIS_URL is not set",
)
async def test_ready_reports_a_reachable_redis(settings: Settings) -> None:
    redis_url = os.environ["REPORTIFY_TEST_REDIS_URL"]
    enabled = settings.model_copy(
        update={"queue_enabled": True, "redis_url": redis_url}
    )
    engine = create_engine(enabled)
    try:
        response = await ready(engine, enabled)
    finally:
        await engine.dispose()

    assert response.status_code == 200
    payload = json.loads(response.body)
    assert payload["status"] == "ready"
    assert payload["redis"] is True
