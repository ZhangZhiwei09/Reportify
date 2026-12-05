# Reportify M18 · Ops Hardening — Spec

> 层级：Chore Spec（交付与运维一致性）
> 依据：`AGENTS.md`、`CLAUDE.md`、`07-api-and-ui.md` §5.5、`09-engineering.md` §9、Dockerfile、`docker-compose.yml`。
> 前置：M0–M17 已实现（418 项测试通过）。存在三处「文档/实现/部署」不一致。

---

## 0. 状态

| 字段 | 值 |
| --- | --- |
| Phase | `Review` |
| Status | `IMPLEMENTED`（等待用户验收） |
| Approval | 用户指令「先做第一组吧」（2026-12-05） |
| 任务单元 | 项目规则文档状态、`/ready` 的 Redis 检查、Compose 迁移入口 |
| 不包含 | CI、镜像构建验证、功能改动 |

**Done Contract**：`AGENTS.md`/`CLAUDE.md` 与实际进度一致；`/ready` 在启用队列时检查 Redis 并如实返回 503；
`docker compose up` 先跑完迁移再启动 api/worker。

---

## 1. 目标与验收

1. `AGENTS.md` §1/§4 与 `CLAUDE.md` 不再声称「尚未开始实现」，改为 M0–M17 已实现。
2. `GET /api/v1/ready`：
   - 始终检查 PostgreSQL，响应体含 `database`；
   - `queue_enabled=true` 时检查 Redis，响应体含 `redis`，任一失败 → 503；
   - `queue_enabled=false` 时不连接 Redis（与旧行为一致）。
3. `docker-compose.yml` 新增一次性 `migrate` 服务（`alembic upgrade head`），api/worker 以
   `service_completed_successfully` 依赖它；Dockerfile 运行镜像包含 `alembic.ini`。
4. `tests/unit/test_delivery.py` 更新服务集合与依赖断言；`tests/integration/test_health.py` 增加 ready 用例。
5. `ruff`、`pytest` 全绿（含既有 418 项）。

---

## 2. In / Out of Scope

**In**：三处修正、ready 测试、compose 契约测试、09 §9/§11 与 07 §5.5 文档。

**Out**：CI、真实镜像构建、迁移回滚流程、K8s。

---

## 3. Research Findings

| 事实 | 结论 | 影响 |
| --- | --- | --- |
| `ready` 只查 DB，07 写「PG/Redis」 | 实现落后于文档 | 启用队列时 Redis 挂掉仍报 ready |
| 运行镜像未复制 `alembic.ini` | 容器内无法迁移 | 需补 COPY 或改 CLI 参数 |
| Compose 无迁移服务 | `up` 后必须手动 exec | 首次启动会因缺表失败 |
| `redis_url` 仅在启用队列时使用 | ready 只在该模式下检查 | 不改变默认单机行为 |

---

## 4. Open Questions（默认决策）

| # | 问题 | 决策 |
| --- | --- | --- |
| Q1 | ready 检查范围 | DB 必查；Redis 仅在 `queue_enabled` 时查 |
| Q2 | 响应体兼容 | 保留 `status`，新增 `database`/`redis` 字段；不破坏现有探测 |
| Q3 | 迁移服务 | 一次性 `migrate` + `service_completed_successfully` |
| Q4 | 迁移命令 | `alembic upgrade head`（镜像 PATH 已含 `.venv/bin`） |
| Q5 | 文档状态 | 只改状态事实，不改流程与约束 |

---

## 5. Plan（Contract）

### 5.1 File Changes

| 路径 | 动作 | 内容 |
| --- | --- | --- |
| `src/reportify/core/redis.py` | 新增 | `check_redis()`（2s 超时，异常返回 False） |
| `src/reportify/api/routes/system.py` | 更新 | `ready` 查 Redis 并返回分项 |
| `Dockerfile` | 更新 | 运行镜像 COPY `alembic.ini` |
| `docker-compose.yml` | 更新 | `migrate` 服务 + api/worker 依赖 |
| `AGENTS.md`、`CLAUDE.md` | 更新 | 项目状态 |
| `docs/architecture/07-api-and-ui.md`、`09-engineering.md` | 更新 | `/ready` 语义、部署服务、进度 |
| `tests/integration/test_health.py` | 更新 | ready 三态 |
| `tests/unit/test_delivery.py` | 更新 | compose 服务与依赖断言 |

### 5.2 关键签名

```python
async def check_redis(redis_url: str, *, timeout: float = 2.0) -> bool: ...


# GET /api/v1/ready -> {"status": "ready"|"not_ready", "database": bool, "redis": bool|absent}
```

### 5.3 行为细节

- `check_redis`：`redis.asyncio.from_url(..., socket_connect_timeout=timeout, socket_timeout=timeout)` +
  `ping()`；任何异常记 warning 并返回 False；始终 `aclose()`。
- `ready`：`queue_enabled` 且 `redis_url` 为空 → 视为 Redis 不可用（503）；未启用队列不返回 `redis` 键。
- Compose：`migrate` 继承 api 的 DB/secret/workspace/report 环境；api/worker 在迁移完成后启动。

### 5.4 Checklist

- [x] 1. 文档状态修正。
- [x] 2. `/ready` Redis 检查。
- [x] 3. Dockerfile + Compose 迁移。
- [x] 4. 测试与全量回归。

---

## 6. 验证方式

| 项 | 命令 / 操作 | 期望 |
| --- | --- | --- |
| 静态检查 | `uv run ruff check .` | 通过 |
| ready | `pytest tests/integration/test_health.py` | 默认 200；坏 Redis 503 |
| compose | `docker compose config` + 契约测试 | migrate 存在且被依赖 |
| 全量 | `uv run pytest -q` | 全绿 |

---

## 7. 风险与回滚

| 风险 | 缓解 |
| --- | --- |
| ready 变慢 | Redis 2s 超时；仅队列模式 |
| 迁移服务阻塞启动 | 迁移失败即停止，避免半初始化 |
| 文档误改 | 只动状态段落 |

---

## 8. Execute Log

| # | 动作 | 结果 |
| --- | --- | --- |
| 1 | 规则文档 | `AGENTS.md` / `CLAUDE.md` 更新为 M0–M17 已实现；§12+ 说明改为「已实现，细节在 Spec」 |
| 2 | 就绪探针 | 新增 `core/redis.py:check_redis()`；`/ready` 在 `queue_enabled` 时检查 Redis 并返回 `database`/`redis` 分项 |
| 3 | 镜像 | 运行镜像 COPY `alembic.ini`，使容器内 `alembic upgrade head` 可用 |
| 4 | Compose | 新增一次性 `migrate` 服务；api/worker 依赖 `service_completed_successfully` |
| 5 | 文档 | 07 §5.5、09 §9/§11 同步 |
| 6 | 测试 | health 新增 3 例、delivery 更新 1 例；全量 422 passed |

## 9. Verification Evidence

| 项 | 命令 / 操作 | 结果 |
| --- | --- | --- |
| 静态检查 | `uv run ruff check .` | `All checks passed!` |
| 全量测试 | `REPORTIFY_TEST_DATABASE_URL=… REPORTIFY_TEST_REDIS_URL=… uv run pytest -q` | `422 passed, 1 skipped in 146.57s` |
| ready 默认 | `GET /ready`（队列关闭） | 200 `{"status":"ready","database":true}`，无 `redis` 键 |
| ready 坏 Redis | `queue_enabled=true` + 死端口 | 503 `{"status":"not_ready","database":true,"redis":false}` |
| ready 好 Redis | `queue_enabled=true` + 真实 Redis | 200 `redis: true` |
| Compose | `docker compose config --services` | `postgres / migrate / redis / api / worker` |
| 迁移契约 | `pytest tests/unit/test_delivery.py` | migrate 命令与依赖断言通过 |

## 10. Plan-Execution Diff

| 项 | 计划 | 实际 | 原因 |
| --- | --- | --- | --- |
| 探测参数名 | 计划 `timeout` | 改 `wait_seconds` | ruff `ASYNC109` 禁止 async 函数参数名为 `timeout` |
| 响应体 | 计划替换为分项 | 保留 `status` 并新增字段 | 兼容既有探针 |
| 迁移服务依赖 | 计划同 api | 只依赖 postgres | 迁移不需要 Redis |
| 镜像改动 | 计划未定 | 仅 COPY `alembic.ini` | 运行镜像原本缺配置，`alembic` 无法执行 |

## 11. Review Verdict

| 轴 | 检查项 | 结论 | 证据 |
| --- | --- | --- | --- |
| Axis-1 | 目标与验收明确 | PASS | §1（5 条） |
| Axis-1 | 逐条验证 | PASS | §9（7 项证据） |
| Axis-2 | Checklist 完成 | PASS | §5.4 |
| Axis-2 | 偏差记录 | PASS | §10（4 项） |
| Axis-3 | 安全 | PASS | 只读探测；无凭据输出；迁移用环境变量 |
| Axis-3 | 正确性 | PASS | 422 项测试；三态 ready 实测 |
| Axis-3 | 可维护性 | PASS | 探针独立模块；迁移独立服务 |
| Axis-3 | 未覆盖项 | PARTIAL | 镜像构建仍未实测（环境受限） |

**Overall Verdict：PASS（附环境限制）**。三处不一致已消除，首次 `docker compose up` 不再需要手动迁移。

## 12. Gate

- 当前 `Review`，等待用户验收。
- 剩余：CI、真实镜像构建、多 worker 压测、OAuth 设备码。
