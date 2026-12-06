"""Scheduler page closed loop: create, run now, see the run, delete (M31)."""

from __future__ import annotations

import json
import time

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e

JSON_HEADERS = {"Content-Type": "application/json"}


def _post_json(request, path: str, payload: dict) -> dict:
    response = request.post(path, data=json.dumps(payload), headers=JSON_HEADERS)
    assert response.ok, response.text()
    return response.json()


def _wait_run(request, run_id: str, *, wait_seconds: float = 30.0) -> dict:
    deadline = time.monotonic() + wait_seconds
    body: dict = {}
    while time.monotonic() < deadline:
        response = request.get(f"/api/v1/runs/{run_id}")
        assert response.ok, response.text()
        body = response.json()
        if body["status"] in {"succeeded", "failed", "cancelled", "timed_out"}:
            return body
        time.sleep(0.1)
    raise AssertionError(f"run {run_id} never finished: {body}")


def test_scheduler_create_run_now_and_delete(console) -> None:
    page = console.page

    conversation = _post_json(page.request, "/api/v1/conversations", {"title": "调度 E2E"})
    sent = _post_json(
        page.request,
        f"/api/v1/conversations/{conversation['id']}/messages",
        {"content": "为定时任务准备一个分析任务"},
    )
    assert _wait_run(page.request, sent["run_id"])["status"] == "succeeded"

    page.goto("/scheduler")
    page.fill("#schedule-task", sent["task_id"])
    page.fill("#schedule-cron", "*/5 * * * *")
    page.click("#schedule-form button[type=submit]")

    row = page.locator("#schedule-rows tr", has_text="*/5 * * * *")
    expect(row).to_have_count(1, timeout=15_000)

    row.get_by_role("button", name="立即运行").click()
    # Column 7 is the run counter; the scheduled run shows up after reload.
    expect(row.locator("td").nth(6)).to_have_text("1", timeout=20_000)

    page.once("dialog", lambda dialog: dialog.accept())
    row.get_by_role("button", name="删除").click()
    expect(row).to_have_count(0, timeout=15_000)

    assert console.errors == []
