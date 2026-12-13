# Reportify M43 · 时间参数的绑定类型 — Spec

> 层级：Bugfix Spec（Connector · 参数绑定）
> 触发：2026-12-13 接入演示数据 `public.verify_events` 后，第一句带时间窗口的真实请求
> （run `9c102ebd`）在 36 秒后以 `budget_exceeded` 失败；审计里每一次日期过滤的查询都是
> `failed`，错误为 `'str' object has no attribute 'toordinal'`。

---

## 0. 状态

| 字段 | 值 |
| --- | --- |
| Phase | `Review` |
| Status | `IMPLEMENTED`（等待用户验收） |
| Approval | 用户 2026-12-13 要求「启动项目、连库生成报告」，验收中发现缺陷 |
| 任务单元 | 时间列过滤值的类型绑定 + 该路径的回归测试 |

**Done Contract**：时间列（`date` / `timestamp`）上的过滤值与时间窗口以 asyncpg 期望的
Python 类型绑定；文本列保持原样；新增 7 条单元测试；全量 `584 passed`；
带时间窗口的真实请求能产出报告与快照血缘。

---

## 1. 根因

`Filter.value` 是 `Any`，模型按 JSON 传 ISO 字符串（`"2026-11-01"`）。构造器把它原样放进
绑定参数，而 asyncpg 对 `date` 列只接受 `date` 对象，于是每次带日期条件的查询都在执行层失败：

- 失败发生在 `_run_readonly` 之前（参数编码阶段），所以 SQL、白名单、权限三层全部正常，
  排查时容易误判成"查询写错了"；
- 模型看到失败后换写法重试（按月拆成 7 个查询），把工具预算打满 → 最终表现为
  `budget_exceeded`，**掩盖了真实原因**；
- 这是"失败信息不够结构化"的又一次现形：错误码是 `upstream_error`，
  从错误码看不出是参数类型问题。

`TimeRange.start/end` 声明为 `datetime`，Pydantic 会把 ISO 字符串转成 `datetime`，所以它不会
报同样的错；但对 `date` 列仍然传了 `datetime`——属于同一类问题，一并处理。

## 2. 改动

| 文件 | 改动 |
| --- | --- |
| `modules/connectors/postgres.py` | 新增 `_coerce_temporal_values(spec, catalog)`：仅当目标列 `normalized_type == "temporal"` 时，按 `native_type` 把 ISO 字符串/`datetime` 转成 `date` 或 `datetime`；递归处理 `in` / `between` 的列表；同时归一 `time_range` |
| `modules/connectors/postgres.py` | `execute()` 在 `builder.build()` 之前调用它，构造器逻辑与白名单不在本次改动内 |
| `tests/unit/test_temporal_param_binding.py` | 7 条：date 列接受 ISO 字符串、timestamp 列保留 datetime、文本列不动、列表逐元素、time_range 归一、不可解析值放行、未知列不动 |

选择在连接器层而不是 `SafeQueryBuilder` 层做，原因：类型信息来自 `_load_catalog()`
（`ColumnSchema.native_type`），构造器只持有列名集合；扩它的签名会波及所有调用方与既有测试。

## 3. 不做什么

- 不改 `Filter.value: Any`（放宽成 `date | str` 会让模型侧 schema 更复杂，且文本列仍需要字符串）。
- 不把类型感知塞进 `SafeQueryBuilder`（见上）。
- 不改默认工具预算——那是 `.env` 的运行参数，不是代码缺陷（见 §4.1）。
- 不引入 SQL 解析：类型信息来自元数据，不需要猜。

## 4. 验证

| 项 | 命令 / 操作 | 结果 |
| --- | --- | --- |
| 新增用例 | `uv run pytest tests/unit/test_temporal_param_binding.py -q` | 7 passed |
| 连接器相关 | `uv run pytest tests -q -k "connector or query_builder or postgres or redaction"` | 33 passed, 6 skipped |
| 全量 | `REPORTIFY_TEST_DATABASE_URL=… uv run pytest -q` | `584 passed, 6 skipped, 12 deselected` |
| 静态 | `uv run ruff check .` / `uv run ruff format --check .` | 通过（323 files） |
| 真实重跑 | 「各渠道核身成功率 9 月前 vs 11 月后 + 生成报告」（run `5235d6e7`） | **succeeded**，63 秒，17 次工具调用，$0.027 |
| 产物 | `GET /api/v1/reports` | 报告 `d7701862`，12 条快照血缘，HTML 1.0MB |

## 4.1 真实重跑中追加发现

1. **日期绑定失败**（本 Spec 修复）。修复前 run `9c102ebd` 失败。
2. **修复后仍然失败**（run `f4415cca`）：`deepseek-flash` 会按月份 fan-out，每轮并发发出
   7 个 `query_dataset`，四轮撞满 `tool_calls_limit`（25）→ `budget_exceeded`。
   这是**运行参数**问题，已在本地 `.env` 把 `REPORTIFY_RUN_TOOL_CALLS_LIMIT` 调到 60；
   若要改默认值，需要单独立项评估成本与循环检测的相互作用，不在本次范围内。

## 4.2 结论正确性旁证

造数时在 `AI 设备` 渠道内置了"2026-11 起成功率下降"的异常。报告给出的结论是
`91.88% → 67.23%（-24.66pp）`，其余三个渠道均在 ±1.6pp 内，整体 `92.82% → 88.99%`，
并额外做了渠道结构效应的拆解（贡献约 -0.05pp）。结论与造数意图一致，
说明取数、口径与统计链路真实生效，而不是模型在复述先验。

## 5. Gate

- 当前 `Review`。已在本地服务上验证：带时间窗口的请求成功产出报告，数字与造数时的
  内置异常一致。
