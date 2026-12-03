# Reportify M16 · Cross-process Approvals & Cancel — Spec

> 层级：Feature Spec（补齐 M13 的已知限制）
> 依据：`02-agent-runtime.md` §11（失败模式）、`05-conversation-task.md` §6.1/§9、M13 Spec §12。
> 前置：M0–M15 已实现（412 项测试通过）。队列模式下 run 在 worker 执行，但审批续跑与取消仍假设「同进程」。

---

## 0. 状态

| 字段 | 值 |
| --- | --- |
| Phase | `Review` |
| Status | `IMPLEMENTED`（等待用户验收） |
| Approval | 用户指令「补上」（2026-12-03） |
| 任务单元 | 审批通过后把续跑交回队列；worker `resume` 作业与 `cancel_requested_at` 轮询 |
| 不包含 | 分布式锁替代方案、审批通知渠道扩展、跨进程暂停/恢复任意阶段 |

**Done Contract**：`QUEUE_ENABLED=true` 时，API 的 `decide()` 不再本地执行续跑，而是入队 `resume_run`；
worker 从数据库恢复 `history_blob` + 审批结果并执行；API 的 `cancel` 由 worker 轮询 `cancel_requested_at` 生效。

---

## 1. 目标与验收

1. `AgentRuntime` 增加 `resume_launcher`：非空时 `decide()` 只入队续跑，不创建本地任务。
2. `AgentRuntime.resume(run_id)`：worker 入口，校验 `waiting_approval` 且无 `pending` 审批，从 `history_blob` 重建 `ResumeState` 并执行。
3. `QueueLauncher.resume(run_id)` 入队 `resume_run`，`_job_id=resume:<run_id>:<ns>` 允许重复续跑周期。
4. `AgentRuntime(poll_cancel=True)`：按 `cancel_poll_seconds` 轮询 `cancel_requested_at`，命中后取消 token 与本地任务。
5. 进程内模式（`QUEUE_ENABLED=false`）行为与 M15 完全一致。
6. 审批超时逻辑在 worker 内仍然有效（`decide` → 本地续跑，因为 worker 无 `resume_launcher`）。
7. `ruff`、`pytest` 全绿（含既有 412 项）。

---

## 2. In / Out of Scope

**In**：`ResumeLauncher` 类型、`resume`/watcher、队列 `resume`、worker `resume_run`、配置、测试、文档。

**Out**：把审批决策本身放到 worker（仍由 API 记录）；多 worker 间共享 cancelled token；暂停/恢复。

---

## 3. Research Findings

| 事实 | 结论 | 影响 |
| --- | --- | --- |
| 停泊状态已完整落库（`history_blob` + `pending_approvals`） | worker 可由 DB 恢复 | 无需新表 |
| `decide()` 已有「全部决策后同 run 续跑」 | 只需替换启动方式 | 改动集中 |
| `cancel` 只置 DB 标记 + 取消本地 token/task | 跨进程需轮询 DB | 新增 watcher |
| token 只在事件间生效 | 取消必须同时 cancel 本地 task | watcher 内两个动作 |

## 4. Open Questions（默认决策）

| # | 问题 | 决策 |
| --- | --- | --- |
| Q1 | 续跑载体 | `resume_run` 作业（与 `run_task` 并列） |
| Q2 | 取消传播 | DB 轮询（默认 2s），不引入 Redis 控制通道 |
| Q3 | 轮询开销 | 仅 worker 进程开启（`poll_cancel=True`），API 不轮询 |
| Q4 | 重复 resume | 作业 id 带纳秒；`resume()` 幂等校验状态 |
| Q5 | 超时审批 | 在 worker 内 `decide` → 本地续跑（worker 无 resume_launcher） |

---

## 5. Plan（Contract）

### 5.1 File Changes

| 路径 | 动作 | 内容 |
| --- | --- | --- |
| `src/reportify/modules/runtime/schemas.py` | 更新 | `ResumeLauncher` |
| `src/reportify/modules/runtime/runtime.py` | 更新 | `resume_launcher`、`resume()`、取消 watcher、`decide` 分支 |
| `src/reportify/core/queue.py` | 更新 | `RESUME_JOB_NAME`、`QueueLauncher.resume` |
| `src/reportify/core/config.py` | 更新 | `cancel_poll_seconds` |
| `src/reportify/bootstrap.py`、`api/app.py`、`workers/bootstrap.py` | 更新 | 装配 |
| `tests/integration/test_cross_process_approvals.py` | 新增 | 三路径验证 |

### 5.2 关键签名

```python
ResumeLauncher = Callable[[UUID], Awaitable[None]]

async def AgentRuntime.resume(self, run_id: UUID) -> RunOutcome: ...
async def QueueLauncher.resume(self, run_id: UUID) -> None: ...
async def resume_run(ctx, run_id: str) -> str: ...
```

### 5.3 行为细节

- `decide()`：全部决策后 `_cancel_approval_timer`；若有 `resume_launcher` → `await` 它并返回 `resuming`，否则创建本地续跑任务。
- `resume(run_id)`：run 不存在 → 404；状态不是 `waiting_approval` → 返回当前状态（作业幂等）；仍有 pending → `Conflict`；`history_blob` 损坏 → `Conflict`。
- watcher：间隔 `max(0.05, cancel_poll_seconds)`；终态或被取消时退出；命中 `cancel_requested_at` 时 token.cancel + task.cancel。
- `_execute` 结束与 `cancel`/`shutdown` 都停止 watcher，避免泄漏。

### 5.4 Checklist

- [x] 1. `ResumeLauncher` 与 `resume()`。
- [x] 2. 队列 `resume_run` 与 worker 作业。
- [x] 3. 取消 watcher。
- [x] 4. 测试与全量回归。

---

## 6. 验证方式

| 项 | 命令 / 操作 | 期望 |
| --- | --- | --- |
| 静态检查 | `uv run ruff check .` | 通过 |
| 集成 | `pytest tests/integration/test_cross_process_approvals.py` | 3 passed：入队续跑、worker 恢复执行、取消轮询 |
| 全量 | `uv run pytest -q` | 全绿 |

---

## 7. 风险与回滚

| 风险 | 缓解 |
| --- | --- |
| 续跑未入队 / 重复入队 | 状态校验 + 纳秒作业 id；`resume` 幂等 |
| 取消延迟 | 默认 2s 轮询；可调 |
| 轮询增加 DB 压力 | 仅 worker；每个活跃 run 一个 2s 查询 |
| 进程崩溃 | 既有 `recover_stale_runs` 兜底 |

---

## 8. Execute Log

| # | 动作 | 结果 |
| --- | --- | --- |
| 1 | 续跑委派 | `ResumeLauncher`；`decide()` 在队列模式只入队 |
| 2 | worker 恢复 | `runtime.resume()` 从 DB 重建 `ResumeState`；`resume_run` 作业 |
| 3 | 取消 | watcher 轮询 `cancel_requested_at`，取消 token 与本地任务；生命周期清理 |
| 4 | 配置 | `cancel_poll_seconds`（默认 2.0） |
| 5 | 测试 | 3 个集成；全量 418 passed |

## 9. Verification Evidence

| 项 | 命令 / 操作 | 结果 |
| --- | --- | --- |
| 静态检查 | `uv run ruff check .` | `All checks passed!` |
| 全量测试 | `REPORTIFY_TEST_DATABASE_URL=… REPORTIFY_TEST_REDIS_URL=… uv run pytest -q` | `418 passed, 1 skipped in 134.73s` |
| API 不入队本地执行 | `runtime.decide` + 假 resume_launcher | `resuming`；`run_id not in runtime._tasks` |
| worker 恢复 | 真实停泊 run + 直接记录 deny → `runtime.resume` | `succeeded`，被拒工具未执行 |
| 取消轮询 | 慢模型 + `request_cancel` | 0.1s 轮询下 run 变 `cancelled` |

## 10. Plan-Execution Diff

| 项 | 计划 | 实际 | 原因 |
| --- | --- | --- | --- |
| 取消实现 | 计划 token.cancel | 追加 `task.cancel()` | SDK token 只在事件边界生效，长模型调用不会被打断 |
| 作业去重 | 计划固定 job id | `resume:<id>:<ns>` | 同一 run 可有多次审批周期，固定 id 会拒绝第二次 |
| watcher 开关 | 计划按 queue_enabled | 显式 `poll_cancel` | worker 的 launcher 为 None，不能用 launcher 判断 |

## 11. Review Verdict

| 轴 | 检查项 | 结论 | 证据 |
| --- | --- | --- | --- |
| Axis-1 | 目标与验收明确 | PASS | §1（7 条） |
| Axis-1 | 逐条验证 | PASS | §9（4 项证据） |
| Axis-2 | Checklist 完成 | PASS | §5.4 |
| Axis-2 | 偏差记录 | PASS | §10（3 项） |
| Axis-3 | 安全 | PASS | 续跑仍走既有审批门禁；取消只影响本 run |
| Axis-3 | 正确性 | PASS | 418 项测试；三条路径均实测 |
| Axis-3 | 可维护性 | PASS | 复用 `decide`/`_execute`，新增只有委派与轮询 |
| Axis-3 | 未覆盖项 | PARTIAL | 无真实多 worker 集群压测；轮询有 2s 级延迟 |

**Overall Verdict：PASS（附后续项）**。队列模式下审批与取消不再依赖同进程。

## 12. Gate

- 当前 `Review`，等待用户验收。
- 剩余：真实多 worker 集群验证。
