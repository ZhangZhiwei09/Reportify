# Reportify M26 · 报告对比区块 — Spec

> 层级：Feature Spec（报告 Schema 能力）
> 依据：`AGENTS.md` §6、`docs/architecture/06-workspace-skills-templates.md` §8.2、`07-api-and-ui.md` §5.5、
> `src/reportify/modules/reports/schemas.py` / `renderer.py` / `diff.py`。
> 前置：M0–M25 已实现。对比结果目前只能用 `table` 表达，缺字段语义与变化计算；文档 §8.2 明确标注
> `comparison` 未实现。

---

## 0. 状态

| 字段 | 值 |
| --- | --- |
| Phase | `Review` |
| Status | `IMPLEMENTED`（等待用户验收） |
| Approval | 目标轮次指令（2026-12-06，round 3） |
| 任务单元 | `comparison` block 的 schema、渲染、diff、模板校验、测试与文档 |
| 不包含 | PDF 导出、对比区块的显著性检验、跨报告对比、前端编辑 |

**Done Contract**：Report Schema 接受 `comparison` block（至少一行、必须带 `lineage_refs`），
报告渲染出「指标 / 上期 / 本期 / 变化」表格并计算百分比，版本 diff 能列出发生变化的指标。

---

## 1. 目标与验收

1. `ComparisonBlock`：
   - `title`、`current_label`（默认「本期」）、`previous_label`（默认「上期」）、`rows`、`definition`、`lineage_refs`；
   - `ComparisonRow`：`label`、`current`、`previous`、`unit`。
2. `ReportSchema.lineage_refs()` 覆盖新块（现有实现按 `lineage_refs` 属性收集，需测试锁定）。
3. 渲染：表格列「指标 / 上期 / 本期 / 变化」；变化为百分比（一位小数、带符号），
   上期值为 0 时显示 `—`；涨/跌/持平用 class 区分。
4. `diff_schemas` 输出 `comparisons`（每块：行数前后、发生变化的指标名），`identical` 计入对比块。
5. `ALLOWED_BLOCKS` 增加 `comparison`，模板校验同步接受。
6. 单元测试覆盖：schema 校验、lineage 收集、渲染输出、diff、模板校验。
7. `ruff`、全量 pytest 全绿；PR 三个 job 全绿后合并。

---

## 2. In / Out of Scope

**In**：schema、渲染模板与样式、diff 模型与实现、模板校验、单元测试、文档（06/09/README）。

**Out**：PDF、统计显著性、置信区间、跨报告/跨 Task 对比、对比区块的图表化、前端编辑器。

---

## 3. Research Findings

| 事实 | 结论 | 影响 |
| --- | --- | --- |
| `ReportBlock` 为四类 union，`ReportSchema` 只接受这四种 | 新类型必须加入 union，否则被拒 | schema 改动 |
| `lineage_refs()` 用 `getattr(block, "lineage_refs", [])` 收集 | 新块自动纳入，但需测试确认 | 无额外代码 |
| `ALLOWED_BLOCKS` 与 Schema 是两处独立集合 | 必须同时更新，否则模板校验拒绝 | 双处修改 |
| `_prepare_sections` 已为 chart 预计算 `option_json` | 对比块同样在这里预计算变化文本 | 渲染逻辑留在 Python |
| `diff_schemas` 按 `(type, label/title)` 索引 block | 对比块以 title 索引即可 | 新增 `_diff_comparison` |
| 报告模板 HTML 已做自动转义 | 新增字段无需 `|safe` | 安全 |

来源：`src/reportify/modules/reports/{schemas,renderer,diff,templates}.py`、
`templates/report.html.j2`、`06 §8.2`。

---

## 4. Open Questions（默认决策）

| # | 问题 | 决策 |
| --- | --- | --- |
| Q1 | 变化如何计算 | `(current - previous) / abs(previous) * 100`，一位小数带符号 |
| Q2 | 上期为 0 | 显示 `—`，不报错、不做除法 |
| Q3 | 非数值 | schema 只接受数字（`Number`），无需处理 |
| Q4 | diff 粒度 | 行数与发生变化（current 或 previous）的指标名 |
| Q5 | 标签默认值 | 「本期 / 上期」，可被 schema 覆盖 |
| Q6 | 模板校验 | 加入 `comparison`，不强制任何模板使用 |

---

## 5. Plan（Contract）

### 5.1 File Changes

| 路径 | 动作 | 内容 |
| --- | --- | --- |
| `src/reportify/modules/reports/schemas.py` | 更新 | `ComparisonRow` / `ComparisonBlock` / union；`ComparisonChange`；`ReportDiff.comparisons` |
| `src/reportify/modules/reports/renderer.py` | 更新 | 预计算 `comparison_rows` 的变化文本与方向 |
| `src/reportify/templates/report.html.j2` | 更新 | 对比表格与 `.delta` 样式 |
| `src/reportify/modules/reports/diff.py` | 更新 | `_diff_comparison` 与 `identical` 条件 |
| `src/reportify/modules/reports/templates.py` | 更新 | `ALLOWED_BLOCKS` 加入 `comparison` |
| `src/reportify/static/views/reports.js` | 更新 | diff 文本追加对比块变化 |
| `tests/unit/test_report_comparison.py` | 新增 | 5 类断言 |
| `docs/architecture/06-workspace-skills-templates.md`、`07-api-and-ui.md`、`09-engineering.md`、`README.md`、`AGENTS.md`/`CLAUDE.md` | 更新 | 词汇、端点字段、进度与状态 |
| `mydocs/specs/2026-12-06_11-55_Reportify-M26-Comparison-Block.md` | 新增 | 本文件 |

### 5.2 关键片段

```python
class ComparisonRow(BaseModel):
    label: str = Field(min_length=1, max_length=200)
    current: Number
    previous: Number
    unit: str | None = Field(default=None, max_length=32)


class ComparisonBlock(BaseModel):
    type: Literal["comparison"]
    title: str = Field(min_length=1, max_length=200)
    current_label: str = Field(default="本期", max_length=40)
    previous_label: str = Field(default="上期", max_length=40)
    rows: list[ComparisonRow] = Field(min_length=1)
    definition: str = Field(min_length=1, max_length=500)
    lineage_refs: list[UUID] = Field(min_length=1)
```

### 5.3 行为细节

- 变化方向：`up` / `down` / `flat`；样式只用于着色，不改变语义。
- `identical` 判定加入 `comparisons`，diff 为空时仍能正确判断「无变化」。
- 模板校验只放宽集合，不要求任何模板声明对比块。
- diff 的 `changed` 按指标标签去重排序，便于前端稳定展示。

### 5.4 Checklist

- [ ] 1. Schema 与 union。
- [ ] 2. 渲染与样式。
- [ ] 3. diff 与 UI 文本。
- [ ] 4. 模板校验。
- [ ] 5. 测试与文档。
- [ ] 6. 本机与 CI 验证。
- [ ] 7. PR 合并。

---

## 6. 验证方式

| 项 | 命令 / 操作 | 期望 |
| --- | --- | --- |
| 单元 | `pytest tests/unit/test_report_comparison.py -q` | 全过 |
| 渲染 | 同上 | HTML 含变化百分比与 `delta up/down` |
| diff | 同上 | `comparisons[0].changed == ["事件总数"]` |
| 模板 | 同上 | `comparison` 被接受 |
| 全量 | `uv run pytest -q` | 全绿 |
| 静态 | `ruff check` / `format --check` | 通过 |

---

## 7. 风险与回滚

| 风险 | 缓解 |
| --- | --- |
| 新增 block 影响既有模板校验 | 只放宽集合；既有模板不变 |
| 除零 | 上期为 0 显示 `—`，有测试 |
| diff 遗漏 | `identical` 显式纳入 `comparisons` |
| 回滚 | 移除 block 类型与渲染分支，旧数据仍可读（union 外类型会被拒，需保留兼容） |

---

## 8. Execute Log

| # | 动作 | 结果 |
| --- | --- | --- |
| 1 | Schema | `ComparisonRow` / `ComparisonBlock` 加入 union；`ComparisonChange` 与 `ReportDiff.comparisons` |
| 2 | 渲染 | `comparison_rows()` 预计算 `change_text` / `change_class`；模板新增对比表与 `.delta` 样式 |
| 3 | diff | `_diff_comparison()` + `_comparison_index()`；`identical` 计入 `comparisons` |
| 4 | 模板 | `ALLOWED_BLOCKS` 增加 `comparison` |
| 5 | UI | 版本 diff 文本追加对比块行数变化与变化指标 |
| 6 | 测试 | `tests/unit/test_report_comparison.py` 5 条 |
| 7 | 文档 | 06 §8.2、09 §12、架构 README、README、AGENTS/CLAUDE |
| 8 | 验证 | 报告单测 35 passed；全量 459 passed + 1 skipped；ruff/format 通过 |
| 9 | PR | 分支 `feat/m26-comparison-block` → PR #8 → 三个 job → squash 合并 |

## 9. Verification Evidence

| 项 | 命令 / 操作 | 结果 |
| --- | --- | --- |
| 新块用例 | `pytest tests/unit/test_report_comparison.py -q` | 5 passed |
| 报告单测组 | `pytest test_report_comparison.py test_report_renderer.py test_report_diff.py test_report_schema.py -q` | `35 passed in 1.43s` |
| 渲染 | 生成 HTML | 含 `本周` / `上周` / `+25.0%` / `delta up`；零基数渲染 `delta flat` 的 `—` |
| diff | v1(20) → v2(25) | `comparisons[0].changed == ["事件总数"]`，`identical=False`；相同 schema 时 `identical=True` |
| lineage | `lineage_refs()` | 返回对比块的 snapshot id |
| 模板 | `validate("cmp")` | `ok=True`，`sections == ["概览"]` |
| 静态检查 | `uv run ruff check .` / `format --check .` | 通过 |
| 全量（本机） | `pytest -q`（真实 PG/Redis） | `459 passed, 1 skipped in 227.51s` |
| CI | run `47605120126`（PR #8） | `lint` / `image` success；`test` `460 passed, 2 warnings in 88.24s` |

## 10. Plan-Execution Diff

| 项 | 计划 | 实际 | 原因 |
| --- | --- | --- | --- |
| 变化计算位置 | 计划渲染器预计算 | 一致（`comparison_rows()`） | 模板保持简单 |
| diff 粒度 | 计划行数 + 变化指标 | 一致 | — |
| 模板校验返回 | 计划断言 block 列表 | 实际返回 section 标题 | `validate()` 既有契约如此，测试按实际断言 |
| 测试条数 | 计划 5 类 | 5 条 | 与计划一致 |

## 11. Review Verdict

| 轴 | 检查项 | 结论 | 证据 |
| --- | --- | --- | --- |
| Axis-1 | 目标与验收 | PASS | §1（7 条） |
| Axis-1 | 逐条验证 | PASS | §9（9 项） |
| Axis-2 | Checklist | PASS | §5.4 |
| Axis-2 | 偏差 | PASS | §10（4 项） |
| Axis-3 | 安全 | PASS | Jinja2 自动转义；无脚本/外链 |
| Axis-3 | 正确性 | PASS | 除零分支有断言；diff 计入 identical |
| Axis-3 | 可维护性 | PASS | schema/diff/renderer 各一处扩展，模板词汇同步 |
| Axis-3 | 未覆盖项 | PARTIAL | PDF 导出、显著性检验 |

**Overall Verdict：PASS**。文档里长期标注「未实现」的 `comparison` block 已落地，报告可以直接表达环比/同比。

## 12. Gate

- 当前 `Review`，等待用户验收；PR #8 三个检查通过后 squash 合并。
- 下一阶段候选：跨机器多 worker 压测、浏览器 E2E、PDF 导出。
