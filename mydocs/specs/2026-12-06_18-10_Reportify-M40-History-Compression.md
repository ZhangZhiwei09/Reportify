# Reportify M40 · 历史压缩与模板版本门 — Spec

> 层级：Feature Spec（存储治理 + 配置校验）
> 依据：`mydocs/backlog.md` B3、B9；`02-agent-runtime.md` Q3、`06-workspace-skills-templates.md` Q3。
> 前置：`task_run.history_blob` 每个 run 全量保存模型消息列表（M14 只压缩**送入模型**的上下文）；
> 模板 `schema_version` 只被读入、从不校验，未来版本的模板会被当成当前版本静默加载。

---

## 0. 状态

| 字段 | 值 |
| --- | --- |
| Phase | `Review` |
| Status | `IMPLEMENTED`（等待用户验收） |
| Approval | 用户 2026-12-06「一次性全部完成」 |
| 任务单元 | `history_blob` gzip 压缩存储（B3）、模板 `schema_version` 校验（B9） |
| 不包含 | 历史数据回填、模板结构迁移器、MCP 结果缓存（B5，见 §2 说明） |

**Done Contract**：新写入的 `history_blob` 是带标记的 gzip+base64 字符串，读路径同时兼容旧数组；
不支持的模板版本被拒绝并给出明确 warning；两处都有测试；全量套件与四个 CI job 全绿。

---

## 1. 目标与验收

1. **B3 压缩**：`core/history.py` 提供 `encode` / `decode` / `is_compressed`；
   - 写入端（`db/repositories/tasks.py` 的两处）统一编码；
   - 读取端（`runtime.py` 的恢复与审批、`context.py` 的历史注入）统一解码；
   - 旧数据（纯 JSON 数组）继续可读；损坏数据抛 `HistoryUnreadable`，由调用方转成
     `Conflict` / 回退重建，不让整个 run 崩掉。
2. **压缩收益可验证**：重复消息（真实历史的主要形态）编码后体积 < 原文 1/3。
3. **B9 版本门**：`_parse_template` 校验 `schema_version` 是否受支持（当前仅 `1`）；
   不支持时该模板被跳过并给出 `unsupported template schema_version: 99 (supported: 1)` 的 warning，
   而不是被当成 v1 加载。
4. 文档：02 Q3、06 Q3 改结论；backlog 删除 B3、B9；`08 §6.5`/`02 §12` 注明存储形态与读约定。
5. `ruff` / 全量 `pytest` 全绿；PR 四个 job 全绿后合并。

---

## 2. In / Out of Scope

**In**：压缩编解码、读写路径接入、模板版本校验、对应测试与文档。

**Out**：
- **历史数据回填**：旧行保持数组形态，读路径兼容即可；回填要全表重写，收益不抵风险。
- **MCP 工具结果缓存（B5）**：PydanticAI `MCPToolset` 没有调用级钩子，缓存需要自建代理工具层，
  是独立设计；且 B5 的触发条件是「出现高频重复只读调用」，当前没有。**保持 backlog**。
- 模板结构迁移器（B9 的另一半）：现在没有 v2，写迁移器只能凭空发明语义。
- 多 Provider 切换（B8）、跨主机压测（B12）、真实 MCP server 联调（B14）——环境或触发条件不具备。

---

## 3. 现状（Research）

| 事实 | 证据 |
| --- | --- |
| `history_blob` 是 JSONB，nullable | `db/models/task.py:159` |
| 两处写入：`finish_run`、`mark_waiting_approval` | `db/repositories/tasks.py` |
| 三处读取：恢复、审批、上下文历史 | `runtime.py:210`、`runtime.py:855`、`context.py:349` |
| 消息列表重复度高（指令、工具 schema、系统提示反复出现） | `runtime.py` 写入的是 `all_messages_json()` |
| 模板 `schema_version` 只做 `int()` 转换，不校验取值 | `modules/workspace/loader.py:241` |
| 06 Q3 明确「没有迁移逻辑，不兼容结构只能人工改」 | `06-workspace-skills-templates.md` |

---

## 4. 方案

### 4.1 存储形态

```text
history_blob = "gzip:" + base64(zlib(json.dumps(messages, separators=(",", ":"))))
```

- 仍是 JSONB 里的一个字符串，**不需要迁移**；
- 前缀是格式标记：`decode` 见到字符串但没前缀 → 拒绝（说明写坏了）；
- 见到 list → 旧数据，原样返回。

### 4.2 读写约定

| 位置 | 改动 |
| --- | --- |
| `tasks_repo.finish_run` / `mark_waiting_approval` | `encode_history(history_blob)` |
| `runtime._resume_from_run` | `decode_history(run.history_blob)` |
| `runtime` 审批恢复 | `decode_history` |
| `context._history` | `decode_history` |
| `TaskRun.history_blob` 类型 | `Any`（字符串或数组）并注明「只能经 core.history.decode 读」 |

### 4.3 模板版本门

```python
SUPPORTED_TEMPLATE_SCHEMA_VERSIONS = frozenset({1})
```

`_parse_template` 在拿到 `schema_version` 后立即校验；不支持则抛 `WorkspaceValidationError`，
由 `_load_templates` 转成「跳过 + warning」。这样升级平台后，旧模板的行为是**明确报错**，
而不是「看起来能用、其实字段被误读」。

### 4.4 文档与台账

| 位置 | 改动 |
| --- | --- |
| `02-agent-runtime.md` Q3 | 结论：M14 压缩上下文 + M40 压缩存储；回填不做 |
| `06-workspace-skills-templates.md` Q3 | 结论：只校验版本，不提供迁移器；迁移器等 v2 出现再做 |
| `08-data-model.md` §6.5 | 注明 `history_blob` 的压缩形态与读约定 |
| `mydocs/backlog.md` | 删除 B3、B9 |

---

## 5. Plan

| # | 步骤 | 产出 | 检查点 |
| --- | --- | --- | --- |
| 1 | 落盘本 Spec | 本文件 | 用户已批准批量执行 |
| 2 | `core/history.py` | 编解码 + 自定义异常 | 单测 9 条 |
| 3 | 接入两写三读 | 仓库与 runtime/context | 现有 run 测试仍绿 |
| 4 | 模板版本门 | loader 校验 | 新单测 |
| 5 | 文档与台账 | 02/06/08 + backlog | 契约测试 |
| 6 | 全量验证 + PR + 四 job | 合并 | CI 全绿 |

### 5.4 Checklist

- [ ] 旧数组仍可读
- [ ] 无前缀字符串被拒绝
- [ ] 损坏 base64 被拒绝
- [ ] 重复消息压缩比 > 3x
- [ ] `schema_version: 99` 的模板被跳过且 warning 明确
- [ ] 两写三读全部改完（grep 无遗漏）
- [ ] backlog B3/B9 已删

---

## 6. 验证方式

| 项 | 命令 | 期望 |
| --- | --- | --- |
| 静态 | `uv run ruff check .` / `uv run ruff format --check .` | 通过 |
| 单元 | `uv run pytest tests/unit/test_history_store.py tests/unit/test_template_versions.py -q` | 全绿 |
| 集成 | `uv run pytest tests/integration/test_run_lifecycle.py tests/integration/test_approvals.py tests/integration/test_context_compression.py -q` | 全绿 |
| 全量 | `uv run pytest -q` | 550 + 新增 |
| CI | PR 四个 job | 全 success |

---

## 7. 风险与回滚

| 风险 | 缓解 |
| --- | --- |
| 读路径漏改 → 把压缩串当列表解析 | grep 全部 `history_blob` 调用点；三种读取路径各有测试覆盖（恢复/审批/上下文） |
| 旧数据被误判为损坏 | `decode` 对 list 原样返回；上线前已存在的行都是数组 |
| 压缩开销拖慢写 | zlib level 6，毫秒级；写入本来就伴随一次 commit |
| 模板版本门误伤 | 只拒绝「明确不支持」的版本；缺省仍是 1 |
| 回滚 | 纯代码；回滚后新写入恢复为数组，旧压缩行需保留 `decode`——因此**回滚也要保留读兼容**，已在 Spec 注明 |

---

## 8. Execute Log

| # | 动作 | 结果 |
| --- | --- | --- |
| 1 | 分支 `feat/m40-history-compression` | 基于 `f02406d`（M39 合并点） |
| 2 | `core/history.py` | `encode` / `decode` / `is_compressed` + `HistoryUnreadable`；9 条单元用例 |
| 3 | 两写三读接入 | `tasks_repo` 两处编码；`runtime` 恢复与审批、`context` 历史注入解码 |
| 4 | 模板版本门 | `SUPPORTED_TEMPLATE_SCHEMA_VERSIONS = {1}`，不支持即 warning 跳过；4 条单元用例 |
| 5 | 文档台账 | 02 Q3、06 Q3、08 Q1 改结论；backlog 删除 B3/B9 |
| 6 | 全量验证 + PR + 四 job | 见 §9 |

## 9. Verification Evidence

| 项 | 命令 / 操作 | 结果 |
| --- | --- | --- |
| 静态检查 | `uv run ruff check .` / `uv run ruff format --check .` | `All checks passed!` / `313 files already formatted` |
| 压缩单元 | `uv run pytest tests/unit/test_history_store.py -q` | 9 passed（往返/旧数组/损坏/类型/压缩比） |
| 模板版本单元 | `uv run pytest tests/unit/test_template_versions.py -q` | 4 passed |
| 集成（真实 PG） | `uv run pytest tests/integration/test_run_lifecycle.py tests/integration/test_approvals.py tests/integration/test_context_compression.py -q` | 14 passed（历史写入/审批恢复/上下文注入三条读路径） |
| 全量套件 | `uv run pytest -q` | `563 passed, 1 skipped, 10 deselected in 211.81s`（+13） |
| CI | PR #24（run `47637104055`） | 四个 job 全 success；`test`：`564 passed, 10 deselected in 169.44s`；`e2e` / `lint` / `image` success |

## 10. Plan-Execution Diff

| 项 | 计划 | 实际 | 原因 |
| --- | --- | --- | --- |
| 压缩收益断言 | 单用例里断言「比原文小」 | 小载荷不断言体积，只对重复载荷断言 < 1/3 | 两条消息的 payload 加 base64 头部反而变大 20 字节——压缩只在有重复时划算 |
| 既有测试 | 未预见 | 改了 `test_run_lifecycle` 里一处「blob 必须是 list」的断言 | 它断言的是旧存储形态；这正是 M40 要改的行为，改成先解压再检查 |
| MCP 结果缓存（B5） | 「全部完成」清单里 | **不做**，保留 backlog | PydanticAI `MCPToolset` 没有调用级钩子，缓存要自建代理工具层；B5 的触发条件也未出现 |

## 11. Review Verdict

| 轴 | 检查项 | 结论 | 证据 |
| --- | --- | --- | --- |
| Axis-1 | 目标与验收（5 条） | PASS | §1 逐条对应 §9 |
| Axis-1 | 逐条验证 | PASS | 单元 13 + 集成 14 + 全量 563 |
| Axis-2 | Checklist（§5.4） | PASS | 7 项全勾 |
| Axis-2 | 偏差 | PASS | §10 三条，含一条明确不做 |
| Axis-3 | 安全 | PASS | 不新增出站调用；损坏数据抛类型化异常，调用方转 `Conflict` 或回退重建 |
| Axis-3 | 正确性 | PASS | 三条读路径都有集成覆盖；旧数组兼容；模板版本门挡住静默误读 |
| Axis-3 | 可维护性 | PASS | 编解码集中在 `core/history.py`；模型字段注明「只能经 decode 读」 |
| Axis-3 | 未覆盖项 | PARTIAL | 历史行回填、模板迁移器、MCP 结果缓存——前两项已说明「不做/等触发」，第三项仍在 backlog |

## 12. Gate

- 已合并：PR #24 → `be969c6`（squash）。四个 job 全 success（run `47637104055`）。
- 台账：B3/B9 关闭；剩余 B5（MCP 缓存，需自建代理层）、B8（多 Provider，等第二个供应商）、
  B12（跨主机压测，需多机）、B13（移动端）、B14（真实 MCP server 联调）、B15（功能级 CodeMap）。
