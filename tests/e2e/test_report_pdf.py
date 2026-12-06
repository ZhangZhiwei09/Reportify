"""Real Chromium render of a report to PDF (M30, e2e job)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

import pytest

from reportify.modules.reports import pdf, renderer

pytestmark = pytest.mark.e2e


def _html() -> str:
    return renderer.render_report(
        report_id="00000000-0000-0000-0000-000000000010",
        title="PDF 冒烟",
        summary="图与对比都会打印",
        sections=[
            {
                "id": "overview",
                "title": "概览",
                "blocks": [
                    {
                        "type": "kpi",
                        "label": "事件总数",
                        "value": 20,
                        "definition": "events 全量",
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
                    },
                    {
                        "type": "comparison",
                        "title": "环比",
                        "rows": [
                            {"label": "事件总数", "current": 20, "previous": 16, "unit": "次"}
                        ],
                        "definition": "与上期对比",
                    },
                ],
            }
        ],
        lineage={"snapshots": []},
        generated_at=datetime.now(UTC),
        template_name=None,
    )


def test_chromium_renders_the_report_to_pdf() -> None:
    # Production renders from a worker thread (``html_to_pdf``); do the same here
    # so the session-wide console browser does not conflict with the sync API.
    with ThreadPoolExecutor(max_workers=1) as pool:
        payload = pool.submit(pdf.render_pdf, _html()).result()

    assert payload.startswith(b"%PDF")
    assert len(payload) > 5_000
