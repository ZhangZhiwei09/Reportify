"""PDF export endpoint: rendering, caching and the unavailable path (M30)."""

from __future__ import annotations

from reportify.modules.reports import pdf
from tests.support import make_send_message, text_step, tool_step, wait_for_run


def _payload(snapshot_id: str) -> dict:
    return {
        "title": "PDF 测试报告",
        "summary": "导出 PDF",
        "sections": [
            {
                "id": "overview",
                "title": "概览",
                "blocks": [
                    {
                        "type": "kpi",
                        "label": "事件总数",
                        "value": 20,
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
                                "points": [{"x": "ok", "y": 12}, {"x": "error", "y": 8}],
                            }
                        ],
                        "definition": "按 status 分组计数",
                        "lineage_refs": [snapshot_id],
                    },
                ],
            }
        ],
    }


def _one_report(client_factory, snapshot_id: str):
    client = client_factory(
        [tool_step("generate_report", {"report": _payload(snapshot_id)}), text_step("完成。")]
    )
    conversation_id = client.post("/api/v1/conversations", json={}).json()["id"]
    sent = make_send_message(client, conversation_id, "生成 PDF 报告")
    assert wait_for_run(client, sent["run_id"])["status"] == "succeeded"
    reports = client.get("/api/v1/reports?limit=100").json()
    report = next(item for item in reports if item["task_id"] == sent["task_id"])
    return client, report


def test_pdf_is_rendered_once_then_cached(client_factory, seeded_snapshot, monkeypatch) -> None:
    calls: list[str] = []

    async def fake_render(html: str) -> bytes:
        calls.append(html)
        return b"%PDF-1.7 fake"

    monkeypatch.setattr(pdf, "html_to_pdf", fake_render)
    client, report = _one_report(client_factory, str(seeded_snapshot["snapshot_id"]))

    first = client.get(f"/api/v1/reports/{report['id']}/pdf")
    assert first.status_code == 200, first.text
    assert first.headers["content-type"].startswith("application/pdf")
    assert first.content.startswith(b"%PDF")
    assert len(calls) == 1
    assert "PDF 测试报告" in calls[0]

    second = client.get(f"/api/v1/reports/{report['id']}/pdf")
    assert second.status_code == 200
    assert len(calls) == 1, "the cached PDF must not be re-rendered"


def test_pdf_reports_a_missing_browser(client_factory, seeded_snapshot, monkeypatch) -> None:
    async def unavailable(html: str) -> bytes:
        raise pdf.PdfUnavailable("chromium is not available")

    monkeypatch.setattr(pdf, "html_to_pdf", unavailable)
    client, report = _one_report(client_factory, str(seeded_snapshot["snapshot_id"]))

    response = client.get(f"/api/v1/reports/{report['id']}/pdf")

    assert response.status_code == 503, response.text
    assert response.json()["code"] == "dependency_unavailable"
    assert "chromium" in response.json()["detail"]
