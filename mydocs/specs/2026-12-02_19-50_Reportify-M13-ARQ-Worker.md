# Reportify M13 · ARQ Worker & Redis Queue — Spec

> 层级：Feature Spec（部署与运行时架构）
> 依据：`01-system-overview.md` §5/D-01/D-08、`02-agent-runtime.md` §7、`09-engineering.md` §5/§9、`07-api-and-ui.md` §6。
> 前置：M0–M12 已实现（388 项测试通过）。当前 run 全部在 API 进程内执行，`redis_url` 未被使用，SSE 只依赖进程内 broker。

---

## 0. 状态

| 字段 | 值 |
| --- | --- |
| Phase | `Review` |
| Status | `IMPLEMENTED`（等待用户验收） |
| Approval | 用户指令「ARQ worker + Redis 队列、上下文压缩」（2026-12-02） |
| 任务单元 | 服务装配抽取、ARQ worker 执行 run、Redis 事件 fan-out、队列开关与 Compose |
| 不包含 | 多队列/优先级、任务重试策略编排、跨进程审批状态迁移、Redis 持久化调优 |

**Done Contract**：`QUEUE_ENABLED=true` 时 API 只负责建 Run 并入队，worker 执行；事件经 Redis 实时到达
API 的 SSE；`QUEUE_ENABLED=false` 时行为与 M12 完全一致；两套路径共用同一 Runtime 与事件契约。

---

## 1. 目标与验收

1. 抽出 `bootstrap.build_services()`，API 与 worker 共用同一套服务装配（无重复接线）。
2. `REPORTIFY_QUEUE_ENABLED=true` 时：API 创建 `queued` Run 后 enqueue `run_task` 作业，不在本地执行。
3. worker 入口 `arq reportify.workers.arq_settings.WorkerSettings`：启动时装配服务、同步内置工具、恢复 stale run，关闭时释放资源。
4. worker 通过 `AgentRuntime.execute(run_id, request)` 执行**已存在的** queued run（不新建 Run）。
5. Redis fan-out：事件落库后同时发布到 `run:<id>` 频道；API 的 SSE 除本地订阅外还转发 Redis 事件，worker 进程产生的
   事件对浏览器可见；终态后关闭订阅。
6. `QUEUE_ENABLED=false` 时（默认）完全保持现有进程内执行与测试行为。
7. `redis_url` 在启用队列但缺失时启动失败并给出明确错误。
8. `docker-compose.yml` 增加 `worker` 服务与队列相关环境变量。
9. `ruff`、`pytest` 全绿（含既有 388 项；新增 Redis 相关测试在设置 `REPORTIFY_TEST_REDIS_URL` 时运行）。

---

## 2. In / Out of Scope

**In**：`bootstrap.py`、`workers/*`、`core/queue.py`、`core/events.py` 的 Redis fan-out、`api/app.py` 重构、
runtime `launcher`/`execute`、配置项、Compose、测试、文档回写。

**Out**：多 worker 队列隔离、作业优先级/限流、审批决策跨进程迁回 worker（审批仍在 API 进程内完成并发回 worker 继续）、
Redis Sentinel/Cluster、把 maintenance 循环从 API 移走。

---

## 3. Research Findings

| 事实 | 结论 | 影响 |
| --- | --- | --- |
| `EventPublisher` 先写 `run_event` 再发进程内 broker | 事件持久化已跨进程 | 只缺实时 fan-out |
| `sse.event_stream` 先 replay DB，再读本地队列 | 跨进程只需把远端事件注入本地队列 | broker 内加 relay 即可，不改 SSE |
| `AgentRuntime._execute(run_id, request)` 已可独立执行 | worker 直接复用 | 新增 `execute()` 包装 |
| `arq==0.28` 依赖 `redis==5.3`，`uv add` 成功 | 依赖可安装 | 不再阻塞 |
| 审批恢复依赖进程内 `_tasks`/`CancelToken` | 跨进程恢复超出本里程碑 | 审批仍在 API 侧（D-09 记录） |

---

## 4. Open Questions（默认决策）

| # | 问题 | 决策 |
| --- | --- | --- |
| Q1 | 默认是否启用队列 | **否**。单机本地仍走进程内执行，Compose 中显式开启 |
| Q2 | 事件 fan-out | Redis Pub/Sub，频道 `reportify:run:<run_id>`；DB 仍是唯一真相 |
| Q3 | 作业 id | `run:<run_id>`，天然幂等（重复入队被 ARQ 拒绝） |
| Q4 | 审批 | 保持 API 进程内完成；worker 执行的 run 若停泊，续跑仍由 API 的 `_execute` 完成（同一 Runtime 实例在 API 侧不可用 → 见 §10 偏差） |
| Q5 | maintenance | 仍在 API 进程内；worker 不重复跑 |
| Q6 | worker 数量 | 单个 `max_jobs`（默认 4），与 `max_concurrent_runs` 对齐 |

> Q4 说明：本里程碑只把**首次执行**搬到 worker。停泊审批后的续跑仍需要 API 进程内的 deferred 状态；
> 若 run 在 worker 停泊，API 端 `decide()` 会因 `_tasks` 缺失而无法本地续跑 → 该场景在 §10 作为已知限制记录，
> 并在 `queue_enabled` 时对 `scheduled` 以外的人工审批场景给出明确告警。

---

## 5. Plan（Contract）

### 5.1 File Changes

| 路径 | 动作 | 内容 |
| --- | --- | --- |
| `src/reportify/bootstrap.py` | 新增 | `Services` 数据类 + `build_services()` / `close_services()` |
| `src/reportify/api/app.py` | 重构 | lifespan 调用 bootstrap；按开关创建 Redis/队列与 launcher |
| `src/reportify/core/queue.py` | 新增 | `RunRequest` 序列化、`QueueLauncher`、`create_queue_pool` |
| `src/reportify/core/events.py` | 更新 | `EventBroker` 支持 fan-out relay、`RedisFanout`、异步 `publish` |
| `src/reportify/modules/runtime/runtime.py` | 更新 | `launcher` 注入、`execute()` |
| `src/reportify/workers/{__init__,bootstrap,arq_settings}.py` | 新增 | worker 上下文与 ARQ 入口 |
| `src/reportify/core/config.py` | 更新 | `queue_enabled`、`queue_name`、`queue_job_timeout_seconds` |
| `docker-compose.yml`、`.env.example` | 更新 | worker 服务与环境变量 |
| `tests/integration/{test_event_fanout,test_queue_launcher}.py` | 新增 | Redis fan-out、launcher 入队与 worker 执行 |
| `tests/unit/test_queue_payload.py` | 新增 | RunRequest 往返序列化 |

### 5.2 关键签名

```python
async def build_services(settings: Settings, *, model: Model | None = None,
                         launcher: RunLauncher | None = None,
                         fanout: EventFanout | None = None) -> Services: ...
async def close_services(services: Services) -> None: ...

class QueueLauncher:
    async def __call__(self, run_id: UUID, request: RunRequest) -> None: ...

class AgentRuntime:
    async def execute(self, run_id: UUID, request: RunRequest) -> RunOutcome: ...

# workers/arq_settings.py
async def run_task(ctx, run_id: str, payload: dict) -> str: ...
async def startup(ctx) -> None: ...
async def shutdown(ctx) -> None: ...
class WorkerSettings: functions = [run_task]; on_startup = startup; on_shutdown = shutdown
```

### 5.3 行为细节

- `bootstrap.build_services` 顺序与现状一致：engine → session → secret → connectors → registry → publisher（可带 fanout）
  → notifications → reports → maintenance → memory → workspace/assembler → model/agent → mcp → runtime。
- `QueueLauncher` 序列化 `RunRequest`（UUID→str、tuple→list），`_job_id=f"run:{run_id}"`，`_job_timeout=queue_job_timeout_seconds`。
- worker `run_task` 反序列化后调用 `runtime.execute`；异常由 ARQ 记录，run 状态由 runtime 自身落库。
- `RedisFanout.publish` 用 `json.dumps` 序列化 `RunEventView.to_dict()`；订阅端按 `run_id` 频道转发到本地队列。
- `EventBroker.publish` 改为 async：先本地投递，再 `await fanout.publish`（失败只记日志，保证本地不丢）。
- `queue_enabled=true` 且无 `redis_url` → `ValueError`，启动即失败。

### 5.4 Checklist

- [x] 1. bootstrap 抽取与 app 重构。
- [x] 2. 队列 launcher + worker 入口 + `execute()`。
- [x] 3. Redis fan-out 与 SSE 联动。
- [x] 4. Compose / 配置 / 文档。
- [x] 5. 测试与全量回归。

---

## 6. 验证方式

| 项 | 命令 / 操作 | 期望 |
| --- | --- | --- |
| 静态检查 | `uv run ruff check .` | 通过 |
| 序列化单测 | `pytest tests/unit/test_queue_payload.py` | 往返一致 |
| fan-out | `pytest tests/integration/test_event_fanout.py`（需 Redis） | 进程 B 的订阅收到进程 A 的事件 |
| launcher | `pytest tests/integration/test_queue_launcher.py`（需 Redis） | API 入队、worker 函数执行 run 到 succeeded |
| 关闭开关 | 既有全量测试 | 行为不变 |
| 全量 | `uv run pytest -q` | 全绿 |

---

## 7. 风险与回滚

| 风险 | 缓解 |
| --- | --- |
| worker 事件对 SSE 不可见 | Redis fan-out + replay 兜底；断线重连按 `sequence` 补齐 |
| 队列开关引入双路径 | launcher 为 None 时行为与 M12 完全一致；测试默认关闭 |
| 审批停泊在 worker | 文档化限制；`scheduled` 运行不产生审批；人工审批建议 `queue_enabled=false` |
| Redis 抖动 | fan-out 失败只记日志，DB 事件仍完整可 replay |
| 作业重复 | `_job_id=run:<id>` + 单活跃 run 索引双重保护 |

---

## 8. Execute Log

| # | 动作 | 结果 |
| --- | --- | --- |
| 1 | 服务装配 | 新增 `bootstrap.py`（`Services` + `build/close`）；`api/app.py` 改为调用它，行为不变 |
| 2 | 队列 | `core/queue.py`：`RunRequest` 显式序列化、`QueueLauncher`（`_job_id=run:<id>`）、`create_queue_pool` |
| 3 | 运行时 | `RunLauncher` 注入；`start()` 在 launcher 存在时只入队；新增 `execute()` 供 worker 执行已存在的 run |
| 4 | worker | `workers/bootstrap.py`（startup/shutdown/run_task）+ `workers/arq_settings.py`（ARQ CLI 入口） |
| 5 | 事件 | `EventBroker` 支持 Redis fan-out relay；`RedisFanout` 发布/订阅；`EventPublisher` 改为 `await broker.publish` |
| 6 | 部署 | Compose 增加 `worker` 服务；api/worker 均 `REPORTIFY_QUEUE_ENABLED=true` |
| 7 | 配置 | `queue_enabled` / `queue_name` / `queue_job_timeout_seconds`；`redis_url` 缺失时启动即失败 |
| 8 | 测试 | 3 个序列化单测 + 2 个 fan-out + 1 个入队/worker 执行；全量 402 passed |

## 9. Verification Evidence

| 项 | 命令 / 操作 | 结果 |
| --- | --- | --- |
| 静态检查 | `uv run ruff check .` | `All checks passed!` |
| 全量测试 | `REPORTIFY_TEST_DATABASE_URL=… REPORTIFY_TEST_REDIS_URL=… uv run pytest -q` | `402 passed, 1 skipped in 114.75s` |
| worker 入口 | `python -c "from reportify.workers.arq_settings import WorkerSettings"` | `functions=['run_task']`、`queue=reportify`、`max_jobs=4`、`job_timeout=3600` |
| fan-out | `pytest tests/integration/test_event_fanout.py` | 2 passed：跨 EventBroker 收到事件；终态事件关闭流 |
| 入队 → 执行 | `pytest tests/integration/test_queue_launcher.py` | 1 passed：API 侧只入队（`run:<id>` 为 queued、本地无 task），`run_task` 执行后 DB `succeeded` |
| 序列化 | `pytest tests/unit/test_queue_payload.py` | 3 passed（字段往返、默认值、JSON 可序列化） |
| Compose | `docker compose config --services` | `api / worker / postgres / redis` |

## 10. Plan-Execution Diff

| 项 | 计划 | 实际 | 原因 |
| --- | --- | --- | --- |
| 作业超时 | 计划 `_job_timeout` 入队参数 | 改为 `WorkerSettings.job_timeout` | arq 0.28 的 `enqueue_job` 无该参数，超时属于 worker 配置 |
| 执行接口 | 计划 `runtime.execute()` 返回 outcome | 同：`create_task + wait` | 复用既有 `_execute` 与 outcome 存储 |
| 事件发布 | 计划 broker 内 fan-out | `publish` 改为 async，先本地再 Redis | 顺序保证本地 SSE 不依赖 Redis |
| 测试作业状态 | 计划断言作业 in_progress | 改为断言仍 queued | 测试直接调用 worker 函数，不启动真实 arq consumer |
| 清理循环 | 计划维持 API | 同；worker 不跑 maintenance | 避免两个进程重复触发（锁可兜底，但没必要） |
| 审批/取消 | 计划见 Q4 | 明确为**跨进程不支持** | deferred 状态与 CancellationToken 都在进程内；已在 §12 记录 |

## 11. Review Verdict

| 轴 | 检查项 | 结论 | 证据 |
| --- | --- | --- | --- |
| Axis-1 | 目标与验收明确 | PASS | §1（9 条） |
| Axis-1 | 逐条验证 | PASS | §9（7 项证据） |
| Axis-2 | Checklist 完成 | PASS | §5.4 |
| Axis-2 | 偏差记录 | PASS | §10（6 项） |
| Axis-3 | 安全 | PASS | 队列只承载 run id 与已脱敏请求字段；SSRF/审批/审计逻辑不变 |
| Axis-3 | 正确性 | PASS | 402 项测试；真实 Redis fan-out；入队→worker 执行端到端 |
| Axis-3 | 可维护性 | PASS | 单一 `build_services` 装配；launcher 为 `None` 时零行为变化 |
| Axis-3 | 未覆盖项 | PARTIAL | 未启动真实 arq consumer（测试直接调用作业函数）；跨进程审批/取消不支持；无多 worker 压测 |

**Overall Verdict：PASS（附已知限制）**。`QUEUE_ENABLED=false` 与 M12 行为完全一致；开启后 API 不再执行 run，事件经 Redis 到达 SSE。

## 12. Gate

- 当前 `Review`，等待用户验收。
- 已知限制：跨进程的审批续跑与取消（deferred 状态在进程内）；单机默认仍用进程内执行。
- 剩余：OAuth 2.1。
