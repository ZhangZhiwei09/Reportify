"""Rolling a report back to an older version (M25).

A rollback publishes the *bytes* of an existing revision as the new head: the
new version keeps that revision's content hash, points its parent at the head it
replaced and records the source version in ``lineage.rollback``.
"""

from __future__ import annotations

from tests.support import make_send_message, text_step, tool_step, wait_for_run


def _payload(
    snapshot_id: str,
    *,
    kpi: int = 20,
    points: int = 2,
    extra_section: bool = False,
    title: str = "事件状态分布",
) -> dict:
    sections = [
        {
            "id": "overview",
            "title": "概览",
            "blocks": [
                {
                    "type": "kpi",
                    "label": "事件总数",
                    "value": kpi,
                    "definition": "events 表全部行数",
                    "lineage_refs": [snapshot_id],
                },
                {
                    "type": "chart",
                    "title": "状态分布",
                    "chart_type": "bar",
                    "x_label": "status",
                    "series": [
                        {
                            "name": "count",
                            "points": [{"x": f"k{index}", "y": index} for index in range(points)],
                        }
                    ],
                    "definition": "按 status 分组计数",
                    "lineage_refs": [snapshot_id],
                },
                {"type": "text", "text": "口径：全量事件。"},
            ],
        }
    ]
    if extra_section:
        sections.append(
            {
                "id": "trend",
                "title": "趋势",
                "blocks": [{"type": "text", "text": "新增趋势说明。"}],
            }
        )
    return {"title": title, "summary": "按状态统计。", "sections": sections}


def _reports_for_task(client, task_id: str) -> list[dict]:
    reports = client.get("/api/v1/reports?limit=100").json()
    return sorted(
        [item for item in reports if item["task_id"] == task_id],
        key=lambda item: item["version"],
    )


def _two_versions(client_factory, snapshot_id: str):
    first_client = client_factory(
        [tool_step("generate_report", {"report": _payload(snapshot_id)}), text_step("完成。")]
    )
    conversation_id = first_client.post("/api/v1/conversations", json={}).json()["id"]
    sent = make_send_message(first_client, conversation_id, "生成第一版")
    assert wait_for_run(first_client, sent["run_id"])["status"] == "succeeded"
    task_id = sent["task_id"]

    second_client = client_factory(
        [
            text_step("unused"),
            tool_step(
                "generate_report",
                {"report": _payload(snapshot_id, kpi=25, points=3, extra_section=True)},
            ),
            text_step("完成。"),
        ]
    )
    started = second_client.post(f"/api/v1/tasks/{task_id}/runs")
    assert started.status_code == 201, started.text
    assert wait_for_run(second_client, started.json()["id"])["status"] == "succeeded"

    reports = _reports_for_task(second_client, task_id)
    assert [item["version"] for item in reports] == [1, 2]
    return second_client, reports


def test_rollback_republishes_an_older_version(client_factory, seeded_snapshot) -> None:
    snapshot_id = str(seeded_snapshot["snapshot_id"])
    client, reports = _two_versions(client_factory, snapshot_id)
    first, second = reports

    response = client.post(
        f"/api/v1/reports/{second['id']}/rollback",
        json={"version": 1},
    )
    assert response.status_code == 200, response.text
    rolled = response.json()

    assert rolled["version"] == 3
    assert rolled["parent_report_id"] == second["id"]
    assert rolled["id"] != first["id"]
    # Byte-identical to the restored version, not a re-render.
    assert rolled["content_hash"] == first["content_hash"]
    assert (rolled["lineage"].get("rollback") or {})["source_version"] == 1

    revisions = client.get(f"/api/v1/reports/{rolled['id']}/revisions").json()
    assert [(item["version"], item["id"]) for item in revisions] == [
        (1, first["id"]),
        (2, second["id"]),
        (3, rolled["id"]),
    ]
    assert [item["rolled_back_from"] for item in revisions] == [None, None, 1]

    diff = client.get(f"/api/v1/reports/{rolled['id']}/diff").json()
    assert diff["base_version"] == 2
    assert diff["target_version"] == 3
    assert diff["sections_removed"] == ["trend"]
    assert [(item["label"], item["before"], item["after"]) for item in diff["kpis"]] == [
        ("事件总数", 25, 20)
    ]

    # Both files remain downloadable.
    assert client.get(f"/api/v1/reports/{rolled['id']}/download").status_code == 200
    assert client.get(f"/api/v1/reports/{first['id']}/download").status_code == 200

    notifications = client.get("/api/v1/notifications?limit=100").json()
    matching = [item for item in notifications if item.get("report_id") == rolled["id"]]
    assert matching, "rollback should be announced"
    assert "回滚" in matching[0]["title"]


def test_rollback_to_the_current_version_is_a_conflict(
    client_factory,
    seeded_snapshot,
) -> None:
    snapshot_id = str(seeded_snapshot["snapshot_id"])
    client, reports = _two_versions(client_factory, snapshot_id)
    second = reports[-1]

    response = client.post(
        f"/api/v1/reports/{second['id']}/rollback",
        json={"version": 2},
    )

    assert response.status_code == 409, response.text
    assert response.json()["code"] == "conflict"


def test_rollback_to_an_unknown_version_is_not_found(
    client_factory,
    seeded_snapshot,
) -> None:
    snapshot_id = str(seeded_snapshot["snapshot_id"])
    client, reports = _two_versions(client_factory, snapshot_id)
    second = reports[-1]

    response = client.post(
        f"/api/v1/reports/{second['id']}/rollback",
        json={"version": 9},
    )

    assert response.status_code == 404, response.text


def test_a_second_rollback_can_restore_the_newer_version(
    client_factory,
    seeded_snapshot,
) -> None:
    snapshot_id = str(seeded_snapshot["snapshot_id"])
    client, reports = _two_versions(client_factory, snapshot_id)
    first, second = reports

    restored = client.post(
        f"/api/v1/reports/{second['id']}/rollback",
        json={"version": 1},
    ).json()
    again = client.post(
        f"/api/v1/reports/{restored['id']}/rollback",
        json={"version": 2},
    )

    assert again.status_code == 200, again.text
    latest = again.json()
    assert latest["version"] == 4
    assert latest["parent_report_id"] == restored["id"]
    assert latest["content_hash"] == second["content_hash"]
    assert (latest["lineage"].get("rollback") or {})["source_version"] == 2
