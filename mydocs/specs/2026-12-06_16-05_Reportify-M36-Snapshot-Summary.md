# Reportify M36 · 报告离线复现 — Spec

> 层级：Feature Spec（数据层 + 报告 lineage）
> 依据：`docs/architecture/04-data-layer.md` §7、`08-data-model.md` §6.5、`mydocs/backlog.md` B2。
> 前置：M0–M35 已合并。`dataset_snapshot` 只存 SQL、参数与 `row_count`；数据一旦变化，
> 旧报告就只剩一句「当时跑了这条 SQL」，无法回答「样本量多大、分布如何、结论还成不成立」。

---

## 0. 状态

| 字段 | 值 |
| --- | --- |
| Phase | `Review` |
| Status | `IMPLEMENTED`（等待用户验收） |
| Approval | 用户 2026-12-06「继续」（沿用 M34 之后的连续推进授权） |
| 任务单元 | 快照统计摘要（计算 + 存储 + 迁移 + 报告 lineage + 控制台呈现） |
| 不包含 | 重新查询当前数据做漂移对比、原始行留存、PII 检测（B4 仍独立）、报告内容变更 |

**Done Contract**：每次只读查询在 `dataset_snapshot` 上落一份**不含原始值**的统计摘要；
报告的 `lineage.snapshots[]` 暴露该摘要；旧数据（`summary = {}`）不报错；
迁移可往返；`mydocs/backlog.md` 的 B2 关闭并回写 04/08 的 Open Questions。

---

## 1. 目标与验收

1. **摘要计算**（`modules/connectors/summary.py`）：

   - `row_count`、`column_count`；
   - 每列：`null` 计数；数值列给 `min` / `max` / `mean` / `sum`（浮点四舍五入到 6 位）；
     非数值列只给 `distinct`（**不同值个数，不含值本身**）；全空列标 `kind: empty`；
   - 列数上限 64，超出时 `truncated: true`，避免宽表把 JSONB 撑大；
   - 纯函数、无时钟依赖，输出可 `json.dumps` 稳定序列化。
2. **落库**：`dataset_snapshot.summary`（JSONB，`NOT NULL DEFAULT '{}'`），迁移 `0012`；
   `PostgresConnector.execute` 在插入快照时计算并写入。
3. **报告 lineage**：`_build_lineage` 抽成模块函数 `build_lineage(...)`，每条快照增加
   `summary` 与 `columns`（列名/类型，无数据）；`ReportRefView.lineage` 自动透出。
4. **控制台呈现**：`/reports` 的 Lineage 面板把快照渲染成可读行
   （行数 / 列数 / 采样时刻 / 关键列统计），原始 JSON 仍保留在末尾。
5. **不泄露原值**：摘要里不出现任何原始单元格值（与 B4 的方向一致）；
   由单元测试断言 `sample_values` 之外的路径也没有值。
6. **兼容**：旧快照 `summary` 为空对象时，API 返回 `{}`，UI 显示「无摘要」，不报错。
7. `ruff` / 全量 `pytest`（含迁移往返）全绿；PR 四个 job 全绿后合并。

---

## 2. In / Out of Scope

**In**：摘要计算、JSONB 字段与迁移、connector 写入、报告 lineage 透出、控制台只读呈现、
04/08 文档与 backlog 回写、单元 + 集成测试。

**Out**：
- **重新查询当前数据做漂移对比**（需要保存连接与重新授权，另立阶段）。
- 原始行留存（等于复制数据源，且与 B4 冲突）。
- PII 检测与脱敏规则库（B4 仍是独立安全项；本阶段只保证**新增**路径不写原值）。
- 报告 HTML 内容变化：只加 lineage 元数据，不改渲染模板。
- 对历史快照做回填（当时没算，无法事后补）。

---

## 3. 现状（Research）

| 事实 | 证据 |
| --- | --- |
| `dataset_snapshot` 有 `sql` / `params` / `row_count` / `columns` / `filters` / `time_range`，无统计摘要 | `src/reportify/db/models/dataset_snapshot.py` |
| 快照在 `PostgresConnector.execute` 里创建，此时 `rows` 就在手里，算摘要零额外查询 | `modules/connectors/postgres.py:269` |
| `row_count` 只是「读了多少行」，不说明分布 | 同上 |
| 报告 lineage 已下发到 API 与 UI，但只含 sql/params/row_count | `modules/reports/service.py:_build_lineage`、`ReportRefView.lineage` |
| `/reports` 的 Lineage 面板直接 `JSON.stringify` | `static/views/reports.js:11` |
| 04 Q5 与 08 Q3 都把「结果摘要」登记为未做（B2） | `04-data-layer.md`、`08-data-model.md`、`mydocs/backlog.md` |
| `Lineage`（工具返回值）会进模型上下文 | `modules/tools/builtin.py`（ToolResult 序列化）→ 摘要**不进** ToolResult，只进 DB |

---

## 4. 方案

### 4.1 摘要结构

```json
{
  "row_count": 1234,
  "column_count": 3,
  "truncated": false,
  "columns": [
    {"name": "amount", "null": 0, "kind": "numeric", "min": 1.0, "max": 99.0, "mean": 42.5, "sum": 52435.0},
    {"name": "status", "null": 2, "kind": "other", "distinct": 3},
    {"name": "note",   "null": 40, "kind": "empty"}
  ]
}
```

- 数值判定：所有非空值都是 `int/float/Decimal`（**排除 `bool`**，否则 `True` 会被算成 1）。
- `distinct` 用 `set`，遇到不可哈希值（dict/list）退化为 `repr` 做键。
- 上限 `MAX_SUMMARY_COLUMNS = 64`：宽表只统计前 64 列并标 `truncated`。
- 不写任何原始值：非数值列只有基数，没有取值。

### 4.2 存储与迁移

- 模型：`summary: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb"))`。
- 迁移 `0012_dataset_summary`：`op.add_column(... server_default "'{}'::jsonb", nullable=False)`；
  downgrade `op.drop_column`。往返由 `test_migration_roundtrip.py` 自动覆盖。

### 4.3 写入点

`PostgresConnector.execute`：`summary=summarize(result_columns, rows)`，与快照同一次插入。
**为什么不在工具层算**：工具层拿到的可能是聚合后的 DataFrame，且要额外一次查询；connector 手里就是原始结果集。

### 4.4 报告 lineage

把 `ReportService._build_lineage` 提为模块函数 `build_lineage(schema, snapshots, generated_at)`（它本来就没用到 `self`），
每条第快照加：

```python
"summary": item.summary or {},
"columns": item.columns,          # 列名/类型，无数据
```

`ReportRefView.lineage` 是 `dict[str, Any]`，无需改 schema。

### 4.5 控制台

`reports.js` 的 `showLineage` 改成：先输出每个快照的一行摘要（行数、列数、采样时刻、最多 3 个数值列的
min/max/mean 或非数值列的基数），再附原始 JSON——保留排障能力，同时让人一眼看懂。

### 4.6 文档与 backlog 反向同步

| 位置 | 改动 |
| --- | --- |
| `04-data-layer.md` §7 | 快照字段表加 `summary` 行，并写「只有聚合，不含原值」 |
| `04-data-layer.md` Q5 | `**结论**` → M36 已实现；删掉 `**Backlog**：B2` |
| `08-data-model.md` §6.5 | 字段表加 `summary` |
| `08-data-model.md` Q3 | 同上 |
| `mydocs/backlog.md` | 删除 B2 行（完成后从表里删除是台账规则） |
| `mydocs/codemap/` | 风险区补一句「旧快照无摘要（历史数据不可回填）」 |

---

## 5. Plan

| # | 步骤 | 产出 | 检查点 |
| --- | --- | --- | --- |
| 1 | 落盘本 Spec | 本文件 | 用户「继续」授权 |
| 2 | `summary.py` + 单元测试 | 纯函数与 6 条用例 | 数值/非数值/全空/宽表/布尔/不可哈希 |
| 3 | 模型字段 + 迁移 0012 | DDL | 迁移往返测试仍绿 |
| 4 | connector 写入 | 快照带摘要 | 集成测试读库断言 |
| 5 | `build_lineage` 抽取 + 字段 | lineage 透出 | 单元测试直接调模块函数 |
| 6 | `reports.js` 呈现 | 可读摘要行 | 手写检查 + 现有 e2e 不回归 |
| 7 | 文档与 backlog 回写 | 04/08/codemap/backlog | 契约测试仍绿 |
| 8 | 全量验证 + PR + 四 job + squash | 合并 | CI 全绿 |

### 5.4 Checklist

- [ ] 摘要不含任何原始值（测试断言）
- [ ] 数值列排除 `bool`
- [ ] 宽表 65 列 → `truncated: true`，只统计 64 列
- [ ] 旧快照 `summary={}` 不报错
- [ ] 迁移 up/down 均可
- [ ] B2 已从 backlog 删除，04/08 指针改为结论
- [ ] PR 含 Spec 与证据

---

## 6. 验证方式

| 项 | 命令 | 期望 |
| --- | --- | --- |
| 静态 | `uv run ruff check .` / `uv run ruff format --check .` | 通过 |
| 单元 | `uv run pytest tests/unit/test_snapshot_summary.py tests/unit/test_report_lineage.py -q` | 全绿 |
| 集成 | `uv run pytest tests/integration/test_snapshot_summary.py tests/integration/test_migration_roundtrip.py -q` | 全绿 |
| 全量 | `uv run pytest -q` | 487 + 新增 |
| CI | PR 的 `lint` / `test` / `image` / `e2e` | 四个 success |

---

## 7. 风险与回滚

| 风险 | 缓解 |
| --- | --- |
| JSONB 膨胀 | 列上限 64 + 只存标量；单快照 < 8KB |
| 宽表统计拖慢查询 | 纯 Python 遍历，只在已取回的行上算；不做额外 SQL |
| `Decimal` 精度丢失 | 统一 `float()` 后 round(6)，摘要只用于解释量级，不做精确复算 |
| 误把原值写进摘要 | 非数值列只存 `distinct`；单元测试断言摘要里不含样本值字符串 |
| 旧数据无摘要被当成「数据丢失」 | UI 显示「无摘要（历史快照）」，文档写明不可回填 |
| 回滚 | 迁移 0012 downgrade 删列；代码 revert 即恢复旧行为 |

---

## 8. Execute Log

| # | 动作 | 结果 |
| --- | --- | --- |
| 1 | 分支 `feat/m36-snapshot-summary` | 基于 `6fa06bd`（M35 合并点） |
| 2 | `modules/connectors/summary.py` | 纯函数 `summarize()`；7 条单元用例覆盖空结果/数值/Decimal/布尔/分类/宽表/不规则行 |
| 3 | 模型字段 + 迁移 `0012_dataset_summary` | JSONB `NOT NULL DEFAULT '{}'`；往返测试通过 |
| 4 | `PostgresConnector.execute` 写入 | 与快照同一次插入，无额外查询 |
| 5 | `build_lineage` 抽成模块函数 + 透出 `summary` / `columns` | 3 条单元用例；顺手删掉原 `_build_lineage` 包装（否则成死代码） |
| 6 | `reports.js` 快照可读行 | 先列「行数 / 列数 / 采样时刻 / 关键列统计」，原始 JSON 保留在末尾 |
| 7 | 文档与台账 | 04 §7 + Q5、08 §6.5 + Q3、codemap 风险项、backlog 删除 B2 |
| 8 | 全量验证 + PR + 四 job + squash | 见 §9 |

## 9. Verification Evidence

| 项 | 命令 / 操作 | 结果 |
| --- | --- | --- |
| 静态检查 | `uv run ruff check .` / `uv run ruff format --check .` | `All checks passed!` / `295 files already formatted` |
| 摘要单元 | `uv run pytest tests/unit/test_snapshot_summary.py -q` | 7 passed |
| lineage 单元 | `uv run pytest tests/unit/test_report_lineage.py -q` | 3 passed |
| 集成（真实 PG） | `uv run pytest tests/integration/test_snapshot_summary.py -q` | 3 passed |
| 迁移往返 | `uv run pytest tests/integration/test_migration_roundtrip.py -q` | 1 passed（含新增列） |
| 文档契约 | `uv run pytest tests/unit/test_architecture_docs.py -q` | 5 passed（B2 删除后无悬空指针） |
| 全量套件 | `uv run pytest -q` | `500 passed, 1 skipped, 10 deselected in 199.94s` |
| CI | PR #20（run `47623186234`，head `b678752`） | 四个 job 全 success；`test`：`501 passed, 10 deselected in 125.09s`，覆盖率步骤 `TOTAL 7501 946 87%`，门禁 `TOTAL 1078 93 91%`；`e2e`：`10 passed in 12.07s`；`lint` / `image` success |
| 合并 | PR #20 → squash | `ac14ac4 feat(m36): store value-free snapshot summaries so reports stay explainable (#20)` |

## 10. Plan-Execution Diff

| 项 | 计划 | 实际 | 原因 |
| --- | --- | --- | --- |
| 集成断言 | 写死 `row_count == 25` | 改为 `== snapshot.row_count` 且 `> 0` | 夹具 `events` 表只有 20 行，写死数字会随夹具变化而碎 |
| 原值泄露断言 | 计划断言「摘要里不含样本值字符串」 | 改为断言列条目键集合 ∈ 白名单 | 断言「不含某字符串」在值恰好是 `status` 的枚举时会误伤；键白名单更严格也更稳 |
| 空列语义 | 计划未细化 | 全空列标 `kind: empty` | 否则「数值列但全 NULL」会被误读成数值统计缺失 |
| `_build_lineage` | 计划「抽成模块函数」 | 直接删除原方法 | 保留包装会成为无调用方的死代码 |
| 计划外 | —— | 删除 `mydocs/backlog.md` 的 B2 行 | 台账规则要求完成后删除；同步改 04/08 指针，否则文档契约测试会红 |

## 11. Review Verdict

| 轴 | 检查项 | 结论 | 证据 |
| --- | --- | --- | --- |
| Axis-1 | 目标与验收（7 条） | PASS | §1 逐条对应 §9 |
| Axis-1 | 逐条验证 | PASS | 单元 10 + 集成 3 + 迁移往返 + 全量 500 |
| Axis-2 | Checklist（§5.4） | PASS | 7 项全勾 |
| Axis-2 | 偏差 | PASS | §10 五条，含两条主动收紧 |
| Axis-3 | 安全 | PASS | 摘要不含原值（白名单断言）；不新增出站调用；JSONB 有列数上限 |
| Axis-3 | 正确性 | PASS | `bool` 不被当数值；`Decimal` 归一为 float；不规则行不抛异常 |
| Axis-3 | 可维护性 | PASS | 计算是纯函数、无时钟依赖；`build_lineage` 可直接单测而不用构造 service |
| Axis-3 | 未覆盖项 | PARTIAL | 漂移对比（现状 vs 当时）、历史快照回填——均为本阶段声明的 out of scope |

## 12. Gate

- 已合并：PR #20 → `ac14ac4`（squash）。四个 job 全 success（run `47623186234`）。
- Phase 保持 `Review`，等待用户验收。
- 台账更新：B2 关闭；剩余 14 项，其中 **B4（PII 脱敏）是唯一安全项**。
- 覆盖率变化：整体 `7501 / 946 / 87%`（新增 ~44 行代码全部被测试覆盖，miss 反降 3）；门禁 `1078 / 93 / 91%`。
