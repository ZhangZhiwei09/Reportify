# Reportify M21 · 多 worker 并发 — Spec

> 层级：Chore Spec（运行时并发正确性）
> 依据：`AGENTS.md` §8、`docs/architecture/09-engineering.md` §8/§12、`05-agent-runtime.md` §9、
> `src/reportify/db/repositories/tools.py`、`workers/bootstrap.py`、`core/queue.py`。
> 前置：M0–M20 已实现；队列链路只有「直接调用 `run_task`」的测试，没有真实 arq consumer，
> worker 并发启动也未验证。

---

## 0. 状态

| 字段 | 值 |
| --- | --- |
| Phase | `Review` |
| Status | `IMPLEMENTED`（等待用户验收） |
| Approval | 用户指令「继续按照spec推进，按阶段自动提交pr」（2026-12-05） |
| 任务单元 | 原子化 `sync_builtins` upsert、真实双 worker 消费测试、并发回归用例、文档 |
| 不包含 | 跨机器压测、吞吐基准报告、worker 自动伸缩、任务优先级队列 |

**Done Contract**：两个真实 `arq.worker.Worker` 同时启动、共同消费同一队列，8 个排队 run 全部成功且
每个 run 只执行一次；并发启动不再因 `tool_definition` 唯一键冲突失败。

---

## 1. 目标与验收

1. `upsert_definition` / `upsert_grant` 改为 PostgreSQL 原生
   `INSERT … ON CONFLICT … DO UPDATE … RETURNING`，并发调用不再抛 `UniqueViolationError`。
2. 新增 `tests/integration/test_tool_registry_concurrency.py`：3 个并发 `sync_builtins()` 全部成功，
   最终 `tool_definition` / `tool_grant` 各只有一份。
3. 新增 `tests/integration/test_worker_concurrency.py`：
   - 2 个真实 `Worker`（`max_jobs=4`）同时启动，消费同一队列；
   - 8 个 run 由 API 侧 `QueueLauncher` 入队；
   - 断言：全部 `succeeded`、模型调用次数 == 8（恰好一次）、至少 2 个 run 的执行区间重叠、
     两个 worker 的 `jobs_completed` 之和 == 8 且各自 ≥ 1、队列清空。
4. 文档同步：09 §8 测试策略补「worker 并发」、§12 进度到 M21；AGENTS/CLAUDE 状态与基线。
5. `ruff` 与全量 pytest 全绿；PR 上三个 job 全绿后合并。

---

## 2. In / Out of Scope

**In**：仓库 upsert 原子化、并发单测、双 worker 集成测试、文档与规则文件状态。

**Out**：跨机器/多主机压测、吞吐与延迟基准、自动扩缩容、优先级队列、worker 崩溃恢复压测
（已有 `recover_stale_runs` 单测）、Redis 集群模式。

---

## 3. Research Findings

| 事实 | 结论 | 影响 |
| --- | --- | --- |
| `tests/integration/test_queue_launcher.py` 直接 `await run_task(...)` | 从未有真实 arq consumer 参与 | 需要 `arq.worker.Worker` 驱动 |
| 探测脚本：两个并发 `sync_builtins()` → `worker1 ok (11 specs)`、`worker2 FAILED IntegrityError: UniqueViolationError duplicate key … uq_tool_definition_name` | 并发启动会崩掉一个 worker | 必须原子 upsert |
| `upsert_definition` / `upsert_grant` 均为 select-then-insert，且每条 commit | 竞态窗口大 | 换成 `ON CONFLICT` |
| `tool_definition.name` 唯一；`tool_grant` 唯一约束 `(tool_definition_id, scope, scope_id)` 且 `NULLS NOT DISTINCT` | 可以直接做索引推断 | `on_conflict_do_update(index_elements=…)` |
| `arq.worker.Worker` 暴露 `jobs_completed` / `close()` | 测试内可启停并统计分配 | 断言两个 worker 都真正干活 |
| 两个 worker 在同一进程内运行，但各自持有独立 `Services`（引擎、会话、运行时） | 足以覆盖「多消费者」语义 | 不需要多进程 |

来源：本机探测脚本 `race_probe.py`（2026-12-05 20:20，测试库 + 真实 Redis）、
`arq` 0.26 源码、`src/reportify/db/models/tool.py`。

---

## 4. Open Questions（默认决策）

| # | 问题 | 决策 |
| --- | --- | --- |
| Q1 | worker 数量与并发度 | 2 个 worker × `max_jobs=4`，8 个 run |
| Q2 | 模型延迟 | 每次调用 `asyncio.sleep(0.3)`，用于观测执行区间重叠 |
| Q3 | 并发断言方式 | 进程内记录调用时间戳，计算最大重叠数 ≥ 2 |
| Q4 | 队列清空的判据 | arq 队列 zset 长度为 0 |
| Q5 | 是否预同步 builtins | 否；直接依赖原子 upsert 让两个 worker 同时启动 |
| Q6 | 测试稳定性 | 统一 60s 超时并轮询 DB，失败时输出 run 状态 |

---

## 5. Plan（Contract）

### 5.1 File Changes

| 路径 | 动作 | 内容 |
| --- | --- | --- |
| `src/reportify/db/repositories/tools.py` | 更新 | `upsert_definition` / `upsert_grant` 改为 `pg_insert(...).on_conflict_do_update(...).returning(...)` |
| `tests/integration/test_tool_registry_concurrency.py` | 新增 | 3 个并发 `sync_builtins` |
| `tests/integration/test_worker_concurrency.py` | 新增 | 双 arq worker 消费 8 个 run |
| `docs/architecture/09-engineering.md` | 更新 | §8 测试策略、§12 进度 |
| `AGENTS.md`、`CLAUDE.md` | 更新 | 状态到 M0–M21 与测试基线 |
| `mydocs/specs/2026-12-05_20-25_Reportify-M21-Worker-Concurrency.md` | 新增 | 本文件 |

### 5.2 关键片段

```python
statement = (
    pg_insert(ToolDefinition)
    .values(**values)
    .on_conflict_do_update(
        index_elements=[ToolDefinition.name],
        set_={**mutable_fields, "updated_at": func.now()},
    )
    .returning(ToolDefinition)
)
definition = (await session.execute(statement)).scalar_one()
```

```python
workers = [
    Worker(
        functions=[run_task],
        on_startup=startup,
        on_shutdown=shutdown,
        redis_settings=RedisSettings.from_dsn(REDIS_URL),
        queue_name=queue_name,
        max_jobs=4,
        poll_delay=0.05,
    )
    for _ in range(2)
]
tasks = [asyncio.create_task(worker.async_run()) for worker in workers]
```

### 5.3 行为细节

- upsert 的 `set_` 只覆盖「发现方拥有」的字段：`tool_definition` 的 `kind/display_name/description/input_schema/
  output_schema/risk_level/requires_approval/enabled/updated_at`；`tool_grant` 的 `allowed/risk_acknowledged/granted_by`。
- `RETURNING` 直接返回 ORM 实体，省掉 `refresh()`，并保证并发下拿到的是同一行。
- 测试用 monkeypatch 把 `reportify.bootstrap.build_model` 换成带延迟的 `FunctionModel`，
  worker 启动路径仍走真实 `startup` → `build_services`。
- 两个 worker 同时 `async_run()`，不预同步 builtins，正是为了覆盖并发启动。
- 结束后 `worker.close()` + `await asyncio.gather(..., return_exceptions=True)`，
  再关闭 API 侧 services 与 Redis 池。

### 5.4 Checklist

- [ ] 1. 原子 upsert。
- [ ] 2. 并发 upsert 测试。
- [ ] 3. 双 worker 并发测试。
- [ ] 4. 文档与状态。
- [ ] 5. 本机与 CI 验证。
- [ ] 6. PR 合并。

---

## 6. 验证方式

| 项 | 命令 / 操作 | 期望 |
| --- | --- | --- |
| 并发 upsert | `pytest tests/integration/test_tool_registry_concurrency.py -q` | 通过 |
| 双 worker | `pytest tests/integration/test_worker_concurrency.py -q` | 通过 |
| 全量 | `pytest -q` | 全绿 |
| 静态检查 | `ruff check .` | 通过 |
| CI | PR 三个 job | success |

---

## 7. 风险与回滚

| 风险 | 缓解 |
| --- | --- |
| 测试依赖真实 Redis | 无 `REPORTIFY_TEST_REDIS_URL` 时 skip（与既有队列测试一致） |
| 并发测试偶发慢 | 60s 上限 + 失败输出状态；模型延迟仅 0.3s |
| upsert 覆盖了不该覆盖的字段 | `set_` 明确列出字段；MCP 定义仍走 `upsert_mcp_definition` |
| 回滚 | 恢复 select-then-insert；测试可单独移除 |

---

## 8. Execute Log

| # | 动作 | 结果 |
| --- | --- | --- |
| 1 | 探测竞态 | 修复前：`worker2 FAILED IntegrityError: UniqueViolationError … uq_tool_definition_name`；修复后：两个 `sync_builtins` 均 `ok (11 specs)` |
| 2 | 原子 upsert | `upsert_definition` / `upsert_grant` 改为 `pg_insert(...).on_conflict_do_update(...).returning(...)` |
| 3 | 并发单测 | `tests/integration/test_tool_registry_concurrency.py`：3 个并发 `sync_builtins`，定义/授权各 11 行、无重复 |
| 4 | 双 worker 测试 | `tests/integration/test_worker_concurrency.py`：2 个 `Worker` 同时启动，8 个 run 全部成功 |
| 5 | 文档 | 09 §8/§12、`docs/architecture/README.md`、README、AGENTS/CLAUDE |
| 6 | 验证 | `ruff` 通过；全量 439 passed + 1 skipped |
| 7 | PR | 分支 `feat/m21-worker-concurrency` → PR #3 → 三个 job → squash 合并 |

## 9. Verification Evidence

| 项 | 命令 / 操作 | 结果 |
| --- | --- | --- |
| 竞态复现（修复前） | 并发 `sync_builtins()` 探测 | `worker1 ok (11 specs)` / `worker2 FAILED IntegrityError` |
| 竞态复验（修复后） | 同一探测 | `worker1 ok` / `worker2 ok` / `definitions=11 grants=11` |
| 并发 upsert 单测 | `pytest tests/integration/test_tool_registry_concurrency.py -q` | 1 passed |
| 双 worker 集成 | `pytest tests/integration/test_worker_concurrency.py -q` | 1 passed（8 run succeeded、模型调用 8 次、最大重叠 ≥2、两 worker 均有完成、队列清零、每个 run 1 次 `run_started` + 1 次 `run_completed`） |
| 静态检查 | `ruff check .` | `All checks passed!` |
| 全量（本机） | `pytest -q`（真实 PG/Redis） | `439 passed, 1 skipped in 135.43s` |
| CI | run `47519260888`（PR #3） | `lint` / `image` success；`test` `440 passed, 2 warnings in 55.75s` |

## 10. Plan-Execution Diff

| 项 | 计划 | 实际 | 原因 |
| --- | --- | --- | --- |
| 测试内模型 | 计划只实现 `function` | 同时实现 `stream_function` | Runtime 走流式事件，`FunctionModel` 缺流式回调会断言失败 |
| worker 关闭 | 计划 `worker.close()` | `await worker.close()` + Windows `SIGUSR1` 兜底 | arq 0.26 的 `close()` 是协程；实现里向自己发 `SIGUSR1`，Windows 无此信号 |
| 完成计数 | 计划 `jobs_completed` | 实际属性 `jobs_complete` | arq 命名 |
| 新增文件 | 计划 2 个测试 | 2 个测试 + 1 个探测脚本（已删除） | 探测脚本只用于取证，未入库 |

## 11. Review Verdict

| 轴 | 检查项 | 结论 | 证据 |
| --- | --- | --- | --- |
| Axis-1 | 目标与验收 | PASS | §1（5 条） |
| Axis-1 | 逐条验证 | PASS | §9（7 项） |
| Axis-2 | Checklist | PASS | §5.4 |
| Axis-2 | 偏差 | PASS | §10（4 项） |
| Axis-3 | 安全 | PASS | 每个 run 恰好一次；审批/取消语义未改；upsert 只覆盖发现方字段 |
| Axis-3 | 正确性 | PASS | 双 worker 消费真实 Redis 队列；并发启动不再崩溃 |
| Axis-3 | 可维护性 | PASS | 并发回归用例进入 CI；探测脚本未入库 |
| Axis-3 | 未覆盖项 | PARTIAL | 跨机器/多主机压测与吞吐基准 |

**Overall Verdict：PASS**。「多 worker」从部署声明变成可复现的测试事实，并顺带修掉一个会让第二个 worker 启动即崩的缺陷。

## 12. Gate

- 当前 `Review`，等待用户验收；PR #3 三个检查通过后 squash 合并。
- 下一阶段候选：OAuth 设备码 / `private_key_jwt`、`ruff format` 全仓统一。
