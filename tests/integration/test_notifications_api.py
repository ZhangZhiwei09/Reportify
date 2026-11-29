from __future__ import annotations

import asyncio
import time

from pydantic import SecretStr
from pydantic_ai.messages import ModelResponse, TextPart
from pydantic_ai.models.function import FunctionModel

from tests.integration.mcp_helpers import (
    create_server,
    discover,
    expected_model_name,
    grant,
    unique_slug,
)
from tests.support import (
    make_send_message,
    text_step,
    tool_step,
    wait_for_run,
)


def _report_payload(snapshot_id: str) -> dict:
    return {
        "title": "事件总数",
        "summary": "最小报告。",
        "sections": [
            {
                "id": "overview",
                "title": "概览",
                "blocks": [
                    {
                        "type": "kpi",
                        "label": "事件总数",
                        "value": 20,
                        "definition": "events 全部行数",
                        "lineage_refs": [snapshot_id],
                    }
                ],
            }
        ],
    }


def _slow_model() -> FunctionModel:
    async def _stream(messages, info):  # noqa: ANN001
        await asyncio.sleep(3)
        yield "done"

    def _function(messages, info):  # noqa: ANN001
        return ModelResponse(parts=[TextPart("done")])

    return FunctionModel(_function, stream_function=_stream)


def test_report_generation_creates_a_notification(
    client_factory,
    seeded_snapshot,
) -> None:
    snapshot_id = str(seeded_snapshot["snapshot_id"])
    client = client_factory(
        [
            tool_step("generate_report", {"report": _report_payload(snapshot_id)}),
            text_step("完成。"),
        ]
    )
    conversation_id = client.post("/api/v1/conversations", json={}).json()["id"]
    sent = make_send_message(client, conversation_id, "生成报告")
    run = wait_for_run(client, sent["run_id"])
    assert run["status"] == "succeeded"

    items = [
        item
        for item in client.get("/api/v1/notifications").json()
        if item["run_id"] == sent["run_id"]
    ]
    assert [item["kind"] for item in items] == ["report_generated"]
    assert items[0]["level"] == "info"
    assert items[0]["report_id"]

    before = client.get("/api/v1/notifications/unread-count").json()["unread"]
    assert before >= 1

    read = client.post(f"/api/v1/notifications/{items[0]['id']}/read")
    assert read.status_code == 200
    assert read.json()["read_at"] is not None
    after = client.get("/api/v1/notifications/unread-count").json()["unread"]
    assert after == before - 1

    marked = client.post("/api/v1/notifications/read-all")
    assert marked.status_code == 200
    assert client.get("/api/v1/notifications/unread-count").json()["unread"] == 0


def test_timed_out_run_is_notified_and_delivered(
    client_factory,
    settings,
    fake_webhook,
) -> None:
    fast = settings.model_copy(
        update={
            "run_timeout_seconds": 1,
            "notify_webhook_url": SecretStr(fake_webhook.url),
        }
    )
    client = client_factory([], model=_slow_model(), settings_override=fast)
    conversation_id = client.post("/api/v1/conversations", json={}).json()["id"]
    sent = make_send_message(client, conversation_id, "慢慢来")

    run = wait_for_run(client, sent["run_id"], timeout=30)
    assert run["status"] == "timed_out"

    deadline = time.monotonic() + 10
    items: list[dict] = []
    while time.monotonic() < deadline:
        items = [
            item
            for item in client.get("/api/v1/notifications").json()
            if item["run_id"] == sent["run_id"]
        ]
        if items and items[0]["delivered_at"]:
            break
        time.sleep(0.1)

    assert [item["kind"] for item in items] == ["run_timed_out"]
    assert items[0]["level"] == "error"
    assert items[0]["delivered_at"] is not None
    assert fake_webhook.events and fake_webhook.events[0]["kind"] == "run_timed_out"


def test_parked_approval_creates_a_warning(
    client_factory,
    fake_mcp,
    settings,
) -> None:
    slug = unique_slug()
    model_name = expected_model_name(slug, "echo")
    client = client_factory([tool_step(model_name, {"text": "hi"}), text_step("完成。")])

    server = create_server(client, fake_mcp.url, slug)
    discover(client, server["id"])
    grant(client, server["id"], "echo", risk="destructive", ack=True)

    conversation_id = client.post("/api/v1/conversations", json={}).json()["id"]
    sent = make_send_message(client, conversation_id, "调用危险工具")

    deadline = time.monotonic() + 20
    items: list[dict] = []
    while time.monotonic() < deadline:
        items = [
            item
            for item in client.get("/api/v1/notifications").json()
            if item["run_id"] == sent["run_id"]
        ]
        if items:
            break
        time.sleep(0.05)

    assert [item["kind"] for item in items] == ["approval_required"]
    assert items[0]["level"] == "warning"
    assert items[0]["run_id"] == sent["run_id"]

    # Leave no parked run behind for later tests.
    for approval in client.get(f"/api/v1/runs/{sent['run_id']}/approvals").json()[
        "approvals"
    ]:
        client.post(
            f"/api/v1/runs/{sent['run_id']}/approvals/{approval['approval_id']}",
            json={"decision": "deny"},
        )
    assert wait_for_run(client, sent["run_id"])["status"] in {"succeeded", "failed"}
