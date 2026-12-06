# Reportify M42 · 工具参数错误的可见性与提示 — Spec

> 层级：Bugfix Spec（Runtime · 工具反馈）
> 触发：2026-12-06 验收首次真实 run（`5d6cdf31`）以 `loop_detected` 失败。
> 审计显示模型三次用同一组参数调用 `query_dataset`（同时传 `columns` 与 `aggregates`），
> 而每次的审计状态都是 **succeeded**，summary 里躺着 Pydantic 的校验原文。

---

## 0. 状态

| 字段 | 值 |
| --- | --- |
| Phase | `Review` |
| Status | `IMPLEMENTED`（等待用户验收） |
| Approval | 用户 2026-12-06 要求「启动项目验收」，验收中发现缺陷 |
| 任务单元 | 参数校验失败的状态归类 + `query_dataset` 的 schema 提示 |

**Done Contract**：工具参数被正确解析并写进审计；参数校验失败在审计里是 `failed/invalid_arguments` 而不是 `succeeded`；
`query_dataset` 的 tool 描述明确写出「聚合查询只传 aggregates + group_by，不要同时传 columns」；
单元测试覆盖归类函数；同一句提示下重跑真实请求能成功产出报告。

---

## 1. 根因

三个问题叠加成一次失败，第一个才是致命的：

1. **工具参数根本没被解析**（致命）：`_on_call` 写的是
   `args = part.args if isinstance(part.args, dict) else {}`，而 PydanticAI 把调用参数
   以 **JSON 字符串**放在 `part.args` 上。于是：
   - 审计/事件的 `args_redacted` 永远是 `{}`（排查时看不到模型到底传了什么）；
   - 循环检测的指纹变成 `tool_name:{}`，**同一工具调用 3 次就算「同参重复」**，
     哪怕三次参数完全不同 → 误杀。
   首次失败的真实经过因此是：模型第 1 次传了 `columns + aggregates`（被校验拒绝，看到了错误文本），
   之后按提示修正参数再试，第 3 次调用时被误判成循环，run 直接失败。
2. **状态错判**：PydanticAI 把「参数不合法」以 `ToolReturnPart` 返回（content 是校验原文），
   而 `_on_result` 的兜底分支是「不是 denied/timeout 就算 succeeded」→ 审计里显示成功。
3. **提示缺失**：`query_dataset` 的描述没写 `columns` 与 `aggregates` 互斥，模型第一次必然写错。

## 2. 改动

| 文件 | 改动 |
| --- | --- |
| `modules/runtime/runtime.py` | 新增 `_call_args(part)`：优先 `args_as_dict()`，退化到 `json.loads(args)`；`_on_call` 用它 |
| `modules/runtime/runtime.py` | 抽出模块级 `classify_tool_return(text)`，把校验原文识别为 `failed/invalid_arguments`；`_on_result` 改用它 |
| `modules/tools/builtin.py` | `query_dataset` docstring 写明二选一规则与正确示例 |
| `modules/tools/registry.py` | 同一规则写进 registry 的 `description`（管理面与模型侧都可见） |
| `tests/unit/test_tool_arg_parsing.py` | 5 条：dict 参数、JSON 字符串、非法 JSON、`args_as_dict` 优先、不同参数的指纹不同 |
| `tests/unit/test_tool_return_classification.py` | 6 条状态归类 |

## 3. 不做什么

- 不修改 `QuerySpec` 的互斥规则（它是对的：明细与聚合本就是两种查询）。
- 不改 PydanticAI 的重试策略（`tool_error_behavior`）。
- 不动循环检测阈值（它正确发挥了作用）。

## 4. 验证

| 项 | 命令 / 操作 | 结果 |
| --- | --- | --- |
| 静态 | `uv run ruff check .` / `uv run ruff format --check .` | 通过（319 files） |
| 参数解析 | `uv run pytest tests/unit/test_tool_arg_parsing.py -q` | 5 passed |
| 状态归类 | `uv run pytest tests/unit/test_tool_return_classification.py -q` | 6 passed |
| JSONB 载荷 | `uv run pytest tests/unit/test_event_payload_json.py -q` | 6 passed |
| 全量 | `uv run pytest -q` | `582 passed, 1 skipped, 12 deselected` |
| 真实重跑 | 同一句请求（run `d9ce1cc2`） | **succeeded**；事件 `plan → model_request×6 → tool_call×8 → report_generated → usage → run_completed` |
| 产物 | `GET /api/v1/reports` + `…/download` | 1 份 1.0MB HTML：3 个 KPI（338,832.88 元 / 600 单 / 已支付 108,173.31 元）+ region 占比表 + 图表 + lineage 快照摘要 |

## 4.1 真实重跑中追加发现的两个缺陷

同一句请求前后失败 4 次，每次都暴露下一层问题（都被这次修复覆盖）：

1. `part.args` 是 JSON 字符串 → 审计参数为空、循环检测误杀（**致命**）。
2. 参数校验失败被记成 `succeeded`。
3. `usage.cost` 是 `Decimal`，`run_event.payload` 写 JSONB 时崩。
4. 同一个 `Decimal` 在 `message.payload` 里再崩一次——所以最终把强制转换收敛到
   `core/jsonable.py`，并接进 `run_event` / `message` / `task_run.usage` / `tool_call_audit` 四处写入。

## 5. Gate

- 当前 `Review`。已在本地服务上验证：同一句请求 run `succeeded` 并产出报告。
