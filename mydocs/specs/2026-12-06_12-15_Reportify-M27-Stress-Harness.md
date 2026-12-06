# Reportify M27 · 队列压测工具 — Spec

> 层级：Chore Spec（性能验证工具）
> 依据：`AGENTS.md` §8、`docs/architecture/09-engineering.md` §8/§12、`core/queue.py`（M13）、`workers/bootstrap.py`。
> 前置：M0–M26 已实现。M21 验证了「同一进程内两个 worker 消费 8 个 run」，但没有可复现的、
> 跨进程的压测入口，吞吐与尾延迟没有数据。

---

## 0. 状态

| 字段 | 值 |
| --- | --- |
| Phase | `Review` |
| Status | `IMPLEMENTED`（等待用户验收） |
| Approval | 目标轮次指令（2026-12-06，round 4） |
| 任务单元 | 跨进程压测脚本、统计函数与单测、文档 |
| 不包含 | 跨主机（多机器）压测、CI 常规 job、生产压测、吞吐基线门禁 |

**Done Contract**：`python -m scripts.stress_queue --workers N --runs M` 能拉起 N 个独立 worker 进程消费同一
队列，全部 run 成功且恰好一次，输出吞吐、p50/p95 与 `workers_started`；进程正常退出并清理 Redis 键。

---

## 1. 目标与验收

1. `scripts/stress_queue.py`：
   - 父进程：建连、清场、播种 `M` 个会话/任务/消息、经 `QueueLauncher` 入队、拉起 `N` 个子进程、
     轮询 DB 到全部终态、写停止键、等待子进程退出、统计并输出报告。
   - 子进程（`--worker`）：用延迟脚本模型构建服务，`arq.Worker` 消费同一队列，监听停止键后
     `await worker.close()` 优雅退出并 `close_services`。
2. 统计：wall time、throughput（runs/s）、duration p50/p95/max（来自 `task_run.started_at/finished_at`）、
   `run_started` 事件计数（恰好一次）、`workers_started`（Redis hash 登记）。
3. 失败语义：任一 run 非 `succeeded`、事件计数 ≠ 1、或超时 → 退出码 1；成功 → 0。
4. 纯函数（`percentile` / `summarize`）有单元测试；脚本可被 `python -m scripts.stress_queue` 导入执行。
5. 文档：09 §8/§12、README 验证段、AGENTS/CLAUDE 状态。
6. `ruff`、全量 pytest 全绿；PR 三个 job 全绿后合并。

---

## 2. In / Out of Scope

**In**：`scripts/stress_queue.py`、`scripts/__init__.py`、统计单测、文档与状态。

**Out**：真实 LLM 调用（用延迟脚本模型替代）；跨主机压测；CI 常规跑压测（保持 CI 时长）；
吞吐 SLO 门禁；容器内压测（compose 的 worker 需真实模型密钥）。

---

## 3. Research Findings

| 事实 | 结论 | 影响 |
| --- | --- | --- |
| `task_run` 有 `started_at` / `finished_at` | 可直接算每条 run 的耗时与吞吐 | 无需额外埋点 |
| `arq.Worker` 支持 `ctx=` 预置 | 子进程可绕过 startup，直接注入带模型的服务 | 不需要测试后门进生产代码 |
| M21 结论：`close()` 是协程且 Windows 无 `SIGUSR1` | 需 `await worker.close()` + 信号兜底 | 子进程优雅退出 |
| `run_task` 依赖 `ctx["services"]` | 每个子进程自建服务图（独立引擎/连接池） | 真实跨进程语义 |
| 父进程用 `QueueLauncher` 入队 | 与生产 API 入队路径一致 | 压测覆盖真实 payload |

来源：`src/reportify/workers/bootstrap.py`、`core/queue.py`、`db/models/task.py`、M21 Spec（2026-12-06）。

---

## 4. Open Questions（默认决策）

| # | 问题 | 决策 |
| --- | --- | --- |
| Q1 | 模型 | 延迟脚本模型（默认 0.2s），不调用真实 LLM |
| Q2 | 停止方式 | Redis 停止键 + `await worker.close()`，父进程兜底 terminate |
| Q3 | 子进程启动方式 | `sys.executable -m scripts.stress_queue --worker`（无对象序列化） |
| Q4 | 统计时间基准 | DB 的 `started_at` / `finished_at`（跨进程一致） |
| Q5 | 默认规模 | 3 worker × 24 run（本地可调） |
| Q6 | CI | 不加入常规 job；保留单测（纯函数） |

---

## 5. Plan（Contract）

### 5.1 File Changes

| 路径 | 动作 | 内容 |
| --- | --- | --- |
| `scripts/__init__.py` | 新增 | 让脚本可 `-m` 运行并被测试导入 |
| `scripts/stress_queue.py` | 新增 | 父/子模式、播种入队、统计与报告 |
| `tests/unit/test_stress_stats.py` | 新增 | `percentile` / `summarize` / 报告字段 |
| `docs/architecture/09-engineering.md` | 更新 | §8 压测入口、§12 进度 |
| `README.md`、`AGENTS.md`、`CLAUDE.md` | 更新 | 验证命令与状态 |
| `mydocs/specs/2026-12-06_12-15_Reportify-M27-Stress-Harness.md` | 新增 | 本文件 |

### 5.2 关键片段

```python
def percentile(values: Sequence[float], fraction: float) -> float:
    """Nearest-rank percentile; small samples stay honest."""


def summarize(durations: Sequence[float], *, wall_seconds: float) -> dict[str, float]:
    return {
        "runs": len(durations),
        "wall_seconds": round(wall_seconds, 3),
        "throughput_per_second": round(len(durations) / wall_seconds, 3) if wall_seconds else 0.0,
        "p50_seconds": round(percentile(durations, 0.50), 3),
        "p95_seconds": round(percentile(durations, 0.95), 3),
        "max_seconds": round(max(durations), 3),
    }
```

### 5.3 行为细节

- 每次运行使用独立队列名（默认 `reportify-stress-<hex>`），避免与开发队列串单。
- 子进程启动后向 `stress:workers:<queue>` 登记 PID；父进程据此报告实际启动数。
- 父进程在结束时删除停止键与登记键，子进程收到停止键后优雅关闭。
- 超时（默认 180s）未完成视为失败：打印未完成状态并退出 1。

### 5.4 Checklist

- [ ] 1. 脚本与统计。
- [ ] 2. 单测。
- [ ] 3. 本地压测证据。
- [ ] 4. 文档与状态。
- [ ] 5. CI 验证与合并。

---

## 6. 验证方式

| 项 | 命令 / 操作 | 期望 |
| --- | --- | --- |
| 单测 | `pytest tests/unit/test_stress_stats.py -q` | 全过 |
| 压测 | `python -m scripts.stress_queue --workers 3 --runs 24` | 退出 0，全部 succeeded |
| 全量 | `uv run pytest -q` | 全绿 |
| 静态 | `ruff check` / `format --check` | 通过 |

---

## 7. 风险与回滚

| 风险 | 缓解 |
| --- | --- |
| 子进程残留 | 停止键 + 父进程 `terminate` 兜底；记录 PID |
| Windows 信号差异 | `SIGUSR1` 兜底；`handle_signals=False` |
| 与开发数据混淆 | 独立队列名 + 独立 run |
| 压测拖慢机器 | 默认规模小；不进入 CI 常规 job |
| 回滚 | 删除脚本与文档；不影响生产路径 |

---

## 8. Execute Log

| # | 动作 | 结果 |
| --- | --- | --- |
| 1 | 脚本 | `scripts/stress_queue.py` + `scripts/__init__.py`；父进程播种/入队/拉起/停止/统计，子进程用延迟脚本模型消费队列 |
| 2 | 子进程 | `arq.Worker(ctx={"services": ...})` 绕过 startup；Redis 停止键 + `await worker.close()` 优雅退出 |
| 3 | 统计 | `percentile()` / `summarize()`；wall、throughput、p50/p95/max 来自 `task_run.started_at/finished_at` |
| 4 | 校验 | 全部 `succeeded`、每条 run 恰好一个 `run_started`、`workers_started == --workers`，否则退出码 1 |
| 5 | 单测 | `tests/unit/test_stress_stats.py` 4 条 |
| 6 | 压测证据 | 见 §9（2×6 冒烟 + 3×24 正式） |
| 7 | 文档 | 09 §8/§12、README、AGENTS/CLAUDE |
| 8 | PR | 分支 `feat/m27-stress-harness` → PR #9 → 三个 job → squash 合并 |

## 9. Verification Evidence

| 项 | 命令 / 操作 | 结果 |
| --- | --- | --- |
| 统计单测 | `pytest tests/unit/test_stress_stats.py -q` | 4 passed |
| 冒烟 | `python -m scripts.stress_queue --workers 2 --runs 6 --delay 0.1` | `wall=0.65s throughput=9.228 runs/s`，两个 worker 各 3 条，`exactly_once=ok` |
| 正式压测 | `python -m scripts.stress_queue --workers 3 --runs 24 --delay 0.2` | `wall=1.821s throughput=13.179 runs/s`，`p50=0.733s p95=0.853s max=0.853s`，`workers_started=3`，三个 worker 各 8 条，`24/24 succeeded`，`exactly_once=ok` |
| 静态检查 | `uv run ruff check .` / `format --check .` | 通过 |
| 全量（本机） | `pytest -q`（真实 PG/Redis） | `463 passed, 1 skipped in 235.19s` |
| CI | run `47606476440`（PR #9） | `lint` / `image` success；`test` `464 passed, 2 warnings in 113.48s` |

## 10. Plan-Execution Diff

| 项 | 计划 | 实际 | 原因 |
| --- | --- | --- | --- |
| 父进程模型 | 计划不需要 | 仍注入延迟模型 | `runtime.start` 在无 agent 时抛 `ModelNotConfigured`（M20 语义） |
| 子进程启动 | 计划 `subprocess.Popen` | `asyncio.create_subprocess_exec` | ruff `ASYNC220`：async 函数不得用阻塞式 Popen |
| 等待参数名 | 计划 `timeout` | `wait_seconds` | ruff `ASYNC109` |
| 统计单测 | 计划覆盖纯函数 | 4 条（percentile 边界 + summarize 空输入） | 与计划一致 |

## 11. Review Verdict

| 轴 | 检查项 | 结论 | 证据 |
| --- | --- | --- | --- |
| Axis-1 | 目标与验收 | PASS | §1（6 条） |
| Axis-1 | 逐条验证 | PASS | §9（6 项） |
| Axis-2 | Checklist | PASS | §5.4 |
| Axis-2 | 偏差 | PASS | §10（4 项） |
| Axis-3 | 安全 | PASS | 独立队列名；无真实 LLM；不新增生产入口 |
| Axis-3 | 正确性 | PASS | 3×24 全成功、恰好一次、worker 数校验 |
| Axis-3 | 可维护性 | PASS | 纯函数统计有单测；脚本独立于生产代码 |
| Axis-3 | 未覆盖项 | PARTIAL | 跨主机压测；CI 常规压测 |

**Overall Verdict：PASS**。「多 worker」从 M21 的同进程验证扩展到跨进程：3 个独立 worker 进程消费同一队列，
24 条 run 全部成功且恰好一次，吞吐与尾延迟可复现。

## 12. Gate

- 当前 `Review`，等待用户验收；PR #9 三个检查通过后 squash 合并。
- 下一阶段候选：跨主机压测、浏览器 E2E、PDF 导出。
