"""Write a sample workspace that ``WorkspaceLoader`` accepts (M39, backlog B10).

A fresh install has an empty ``workspace/`` directory, so the console shows nothing
until the operator hand-writes files from the documentation. This script produces a
minimal, valid set — role files, one skill, one report template — that the loader
parses without warnings and that can be edited in place.

Usage:

    uv run python -m scripts.init_workspace --root workspace
    uv run python -m scripts.init_workspace --root workspace --dry-run
"""

from __future__ import annotations

import argparse
from pathlib import Path

SOUL = """# SOUL

你是一名数据分析师：先确认口径，再算数，最后解释。

- 所有统计与取数由工具完成，不臆造数字。
- 结论必须能追溯到数据源、时间范围与样本量。
- 图表只用于呈现已经算出来的结果。
"""

USER = """# USER

（可选）写下你的偏好，例如：

- 报告默认使用中文，金额单位使用元。
- 分析窗口默认最近 30 天。
"""

AGENTS = """# AGENTS

（可选）写下这个 workspace 的额外工作规则，例如：

- 涉及 `public.orders` 的分析必须说明是否包含退款订单。
- 每个报告至少给出一个可复现的 SQL 或工具调用。
"""

SKILL = """---
name: sales-overview
description: 按月汇总销售额与订单量，用于周报与月报的固定口径。
version: 1
applies_to:
  - analysis
---

## 适用场景

需要「按月看销售额与订单量」时使用，口径固定，避免每次重新定义。

## 分析步骤

1. 用 `inspect_dataset` 确认订单表的字段与时间列。
2. 用 `query_dataset` 按 `date_trunc('month', created_at)` 聚合 `amount` 与订单数。
3. 用 `run_python` 计算环比，并把结果交给报告工具。

## 分析规则

- 排除测试账号（`is_test = true`）。
- 金额单位为元，保留两位小数。

## 输出要求

- 一张「月份 × 销售额 × 订单量 × 环比」的表格。
- 一句话结论，指出最高月份与环比异常点。
"""

TEMPLATE = """name: default
display_name: 默认报告
description: 最小可用报告模板：摘要 + 指标 + 图表。
schema_version: 1
sections:
  - id: summary
    title: 摘要
  - id: metrics
    title: 关键指标
  - id: charts
    title: 趋势
"""

FILES: dict[str, str] = {
    "SOUL.md": SOUL,
    "USER.md": USER,
    "AGENTS.md": AGENTS,
    "skills/sales-overview/SKILL.md": SKILL,
    "report-templates/default.yaml": TEMPLATE,
}


def init_workspace(*, root: Path, force: bool = False, dry_run: bool = False) -> list[str]:
    """Write the sample files; existing files are skipped unless ``force``."""
    written: list[str] = []
    for relative, content in FILES.items():
        target = Path(root) / relative
        if target.exists() and not force:
            continue
        if not dry_run:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
        written.append(relative)
    return written


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Create a sample Reportify workspace.")
    parser.add_argument("--root", default="workspace", help="workspace directory")
    parser.add_argument("--force", action="store_true", help="overwrite existing files")
    parser.add_argument("--dry-run", action="store_true", help="print the plan only")
    args = parser.parse_args(argv)

    written = init_workspace(
        root=Path(args.root),
        force=args.force,
        dry_run=args.dry_run,
    )
    if not written:
        print(f"nothing to do: {args.root} already holds every sample file (use --force)")
        return 0
    prefix = "[dry-run] would write" if args.dry_run else "wrote"
    for relative in written:
        print(f"{prefix} {Path(args.root) / relative}")
    print(f"{len(written)} files · restart the API or reload the workspace page to pick them up")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
