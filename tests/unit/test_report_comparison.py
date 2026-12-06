"""``comparison`` block: schema, rendering, diff and template vocabulary (M26)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest
from pydantic import ValidationError

from reportify.modules.reports import renderer
from reportify.modules.reports.diff import diff_schemas
from reportify.modules.reports.schemas import ReportSchema
from reportify.modules.reports.templates import ALLOWED_BLOCKS, ReportTemplateService
from reportify.modules.workspace.loader import WorkspaceLoader

SNAPSHOT = uuid4()


def _block(*, current: int = 25, previous: int = 20) -> dict:
    return {
        "type": "comparison",
        "title": "环比",
        "current_label": "本周",
        "previous_label": "上周",
        "rows": [
            {
                "label": "事件总数",
                "current": current,
                "previous": previous,
                "unit": "次",
            },
            {"label": "错误率", "current": 0, "previous": 0},
        ],
        "definition": "按周聚合计数",
        "lineage_refs": [str(SNAPSHOT)],
    }


def _schema(**overrides) -> ReportSchema:
    payload = {
        "title": "周报",
        "summary": "环比",
        "sections": [
            {
                "id": "overview",
                "title": "概览",
                "blocks": [_block(**overrides)],
            }
        ],
    }
    return ReportSchema.model_validate(payload)


def test_comparison_block_validates_and_collects_lineage() -> None:
    schema = _schema()

    assert schema.lineage_refs() == [SNAPSHOT]
    block = schema.sections[0].blocks[0]
    assert block.type == "comparison"
    assert block.current_label == "本周"
    assert block.rows[0].current == 25


def test_comparison_block_requires_rows_and_lineage() -> None:
    empty_rows = _block()
    empty_rows["rows"] = []
    with pytest.raises(ValidationError):
        ReportSchema.model_validate(
            {"title": "t", "sections": [{"id": "s", "title": "S", "blocks": [empty_rows]}]}
        )

    no_lineage = _block()
    no_lineage["lineage_refs"] = []
    with pytest.raises(ValidationError):
        ReportSchema.model_validate(
            {"title": "t", "sections": [{"id": "s", "title": "S", "blocks": [no_lineage]}]}
        )


def test_renderer_prints_period_change() -> None:
    html = renderer.render_report(
        report_id="00000000-0000-0000-0000-000000000001",
        title="周报",
        summary="",
        sections=[{"id": "overview", "title": "概览", "blocks": [_block()]}],
        lineage={"snapshots": []},
        generated_at=datetime.now(UTC),
        template_name=None,
    )

    assert "本周" in html
    assert "上周" in html
    assert "+25.0%" in html
    assert "delta up" in html
    # Zero baseline must not divide by zero; it renders a dash.
    assert '<td class="delta flat">—</td>' in html
    assert "口径：按周聚合计数" in html


def test_diff_reports_changed_comparison_metrics() -> None:
    base = _schema(current=20).model_dump(mode="json")
    target = _schema(current=25).model_dump(mode="json")

    diff = diff_schemas(base, target, base_version=1, target_version=2)

    assert diff.identical is False
    assert len(diff.comparisons) == 1
    assert diff.comparisons[0].title == "环比"
    assert diff.comparisons[0].rows_before == 2
    assert diff.comparisons[0].rows_after == 2
    assert diff.comparisons[0].changed == ["事件总数"]

    same = diff_schemas(base, base, base_version=1, target_version=1)
    assert same.identical is True
    assert same.comparisons == []


def test_template_vocabulary_accepts_comparison(workspace_root: Path) -> None:
    assert "comparison" in ALLOWED_BLOCKS
    (workspace_root / "report-templates" / "cmp.yaml").write_text(
        "schema_version: 1\n"
        "name: cmp\n"
        "display_name: 对比\n"
        "description: 含对比区块\n"
        "sections:\n"
        "  - id: overview\n"
        "    title: 概览\n"
        "    blocks: [comparison, kpi]\n",
        encoding="utf-8",
    )
    service = ReportTemplateService(WorkspaceLoader(workspace_root))

    result = asyncio.run(service.validate("cmp"))

    assert result["ok"] is True
    assert result["sections"] == ["概览"]
