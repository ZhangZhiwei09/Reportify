# 09 · 工程方案

> 依赖：`01-system-overview.md`、`08-data-model.md`。  
> 目标：单机、本地优先、Docker 可部署；不为未来规模预付复杂度。

---

## 1. Purpose

定义代码如何组织、依赖如何锁定、配置如何注入、测试如何证明正确、部署如何复现。本文是实现的工程契约，不包含业务代码。

---

## 2. Non-Goals

- 不做微服务、Kubernetes、服务网格。
- 不做多环境 CI/CD 平台工程；只要求本地与 Docker 可复现。
- 不引入前端构建链。
- 不承诺高可用与水平扩展。

---

## 3. 仓库结构

```text
Reportify/
├── pyproject.toml
├── uv.lock
├── alembic.ini
├── Dockerfile
├── docker-compose.yml
├── .env.example
├── AGENTS.md
├── CLAUDE.md
├── README.md
├── docs/
│   ├── architecture/
│   └── reportify-design-demos/
├── mydocs/
│   ├── specs/
│   └── codemap/
├── src/reportify/
│   ├── main.py
│   ├── api/
│   │   ├── app.py
│   │   ├── deps.py
│   │   ├── sse.py
│   │   └── routes/
│   │       ├── conversations.py
│   │       ├── tasks.py
│   │       ├── runs.py
│   │       ├── data_sources.py
│   │       ├── mcp.py
│   │       ├── workspace.py
│   │       ├── reports.py
│   │       └── system.py
│   ├── core/
│   │   ├── config.py
│   │   ├── db.py
│   │   ├── security.py
│   │   ├── logging.py
│   │   ├── errors.py
│   │   └── events.py
│   ├── modules/
│   │   ├── runtime/
│   │   ├── tools/
│   │   ├── mcp/
│   │   ├── connectors/
│   │   ├── workspace/
│   │   ├── skills/
│   │   ├── conversation/
│   │   ├── reports/          # 最小契约
│   │   └── profiles/         # 最小契约
│   ├── db/
│   │   ├── models/
│   │   ├── repositories/
│   │   └── migrations/
│   ├── workers/
│   │   ├── arq_settings.py
│   │   └── jobs.py
│   ├── templates/
│   └── static/
├── tests/
│   ├── unit/
│   ├── integration/
│   └── fixtures/
└── examples/
    └── workspace/            # 示例配置；运行时 workspace 挂载点不进 git
```

**模块公开面**：每个模块只暴露 `service.py` / `schemas.py` / `__init__.py` 中的公共类型；其他文件视为内部实现。

---

## 4. 依赖与工具链

| 类别 | 选择 | 说明 |
| --- | --- | --- |
| Python | 3.12+ | PydanticAI 要求 ≥3.11 |
| 包管理 | uv | `uv sync --frozen` |
| Web | FastAPI + Uvicorn | 异步 |
| ORM | SQLAlchemy 2.0 async | + asyncpg |
| 迁移 | Alembic | async 模板 |
| 校验 | Pydantic v2 + pydantic-settings | |
| Agent | `pydantic-ai-slim[openai,mcp]>=2.71,<3` | V2 API |
| MCP | 随 PydanticAI 安装的 FastMCP client | 不额外引入官方 SDK |
| 数据 | pandas | ≤100 万行 |
| 模板 | Jinja2 | 自动转义 |
| 队列 | ARQ + redis | `QUEUE_ENABLED=true` 时 run 在 worker 执行；默认单进程内执行 |
| 加密 | cryptography | AES-GCM |
| HTTP | httpx2 | 与 MCP/FastMCP 栈一致 |
| 可观测 | OpenTelemetry SDK（可选 OTLP） | Logfire 可选，不作为依赖 |
| 测试 | pytest + pytest-asyncio | |
| 质量 | ruff + mypy（可选） | CI 阻塞 ruff/pytest |

**版本策略**：

- 应用依赖使用兼容范围 + `uv.lock` 锁定。
- PydanticAI 固定 `>=2.71,<3`；升级需要跑契约测试。
- 不在代码中硬编码模型名；通过配置注入。

---

## 5. 配置

```python
class Settings(BaseSettings):
    app_env: Literal["dev", "test", "prod"] = "dev"
    host: str = "127.0.0.1"
    port: int = 8000
    log_level: str = "INFO"

    database_url: str
    redis_url: str
    workspace_dir: Path
    reports_dir: Path

    secret_key: SecretStr
    key_version: int = 1

    deepseek_api_key: SecretStr
    deepseek_base_url: str = "https://api.deepseek.com"
    deepseek_model: str = "deepseek-flash"

    run_timeout_seconds: int = 900
    run_request_limit: int = 40
    run_tool_calls_limit: int = 25
    run_total_tokens_limit: int = 300_000
    max_concurrent_runs: int = 4

    auth_token: SecretStr | None = None
    otel_exporter_otlp_endpoint: str | None = None
```

规则：

- `.env` 不提交；`.env.example` 只含占位符。
- `secret_key` 缺失时启动失败；生产环境禁止默认值。
- 空白字符串视为未配置：Compose 的 `${FOO:-}` 展开为 `""` 时，`deepseek_api_key` /
  `auth_token` / `notify_webhook_url` 等同于未设置（M20）。
- 配置只从环境/文件读取，不从数据库读取密钥。
- 所有超时、限制、模型名可配置，代码中只保留安全下限。
- `.env.example` 是运维唯一的字段清单，与 `Settings` 由 `tests/unit/test_env_example.py`
  双向校验：新增字段必须补示例，改名后残留的旧变量名会让测试失败（M34）。

---

## 6. 数据库与迁移

- 异步引擎与 Session：请求级 Session；Run 使用独立 Session，避免长事务。
- Alembic 迁移放在 `src/reportify/db/migrations`；启动不自动迁移，部署显式执行。
- 命名约定：`ix_`、`uq_`、`fk_`、`ck_` 前缀。
- 内置工具在启动时幂等 upsert 到 `tool_definition`。
- 清理任务（事件/审计/快照/通知）由 `MaintenanceService` 每小时执行，可按 `POST /maintenance/run` 手动触发；
  多进程用 `pg_try_advisory_xact_lock` 互斥，保留期见 08 §9。
- 定时任务表 `schedule` 的 tick 在 API 进程内运行，`FOR UPDATE SKIP LOCKED` 保证多实例不重复认领。
- 备份：`scripts/backup.py` 逐表 `COPY` 出 CSV + `workspace/`/`reports/` 归档 + 自校验 `manifest.json`；
  `scripts/restore.py` 校验哈希后按「关约束触发器 → COPY → 重置序列 → 比对行数与 revision」恢复。
  操作手册与演练记录见 `docs/runbooks/backup-and-restore.md`（M38）。
  不提供 PITR：RPO 等于上次备份时间。
- 迁移必须可逆：`tests/integration/test_migration_roundtrip.py` 在探针库上跑
  `upgrade head → downgrade base → upgrade head`，任何 `downgrade()` 断链都会让 CI 变红（M34）。

---

## 7. 模块实现规则

1. `api` 只做参数校验、鉴权、调用服务、序列化。
2. 领域服务不依赖 FastAPI 类型（`Request`、`HTTPException`）。
3. 跨模块调用通过 Protocol；禁止导入其他模块的 `internal` 文件。
4. 所有外部 I/O（PG、Redis、HTTP、MCP）都经过适配器，便于替换与测试。
5. 禁止 `eval` / `exec` / 动态 import 用户内容；禁止 shell 拼接。
6. 时间统一 UTC；ID 应用层生成。
7. 日志只写结构化字段，不拼接敏感信息。

---

## 8. 测试策略

| 层 | 范围 | 工具 |
| --- | --- | --- |
| 单元 | Query Builder、SSRF、授权判定、状态机、上下文裁剪、模板校验 | pytest |
| 集成 | PostgreSQL 迁移与仓库、Connector 只读、ARQ 任务 | pytest + 测试容器/Compose |
| 契约 | API 错误模型、SSE 事件 schema、Report Schema | pytest + JSON Schema |
| Agent | 用测试模型或 Fake Model 驱动工具循环，不调用真实 DeepSeek | PydanticAI 测试能力（以实际版本 API 为准） |
| MCP | 本地 Fake MCP Server：发现、调用、超时、错误语义 | FastMCP 测试 Server |
| 并发 | 双 arq worker 消费同一队列、并发 `sync_builtins` | pytest + 真实 Redis + PostgreSQL |
| 压测 | 跨进程 worker 消费与吞吐/尾延迟 | `python -m scripts.stress_queue`（M27） |
| 端到端 | 10 个管理台页面 + 会话/建服/报告表头/记忆增删查/定时任务闭环/布局不变量（桌面 1280/1024 + 手机 390/360，M41） | Playwright + Chromium（M28–M33、M41，`pytest -m e2e`） |

要求：

- CI 默认不访问外网、不调用真实 LLM。
- 安全相关模块（SSRF、授权、查询构造、脱敏）必须有负面用例。
- 迁移必须有升级测试；禁止只改模型不写迁移。
- 并发写入（工具注册表 upsert、worker 启动）必须幂等，允许多副本同时启动（M21）。
- 覆盖率目标：核心安全与 Runtime ≥70%，整体不设硬指标。M34 把目标落成门禁：CI 的 `test`
  job 用 `pytest -q --cov=reportify` 采集，再由
  `coverage report --include="*/core/ssrf.py,*/modules/security/*,*/modules/runtime/*,*/modules/connectors/query_builder.py" --fail-under=70`
  判定（基线：security+runtime 92%，整体 87%）。默认 `pytest -q` 不加载 coverage，避免本地套件变慢。

### 8.1 持续集成（M19/M20）

`.github/workflows/ci.yml` 在 push 到 `main`、开 PR 与手动触发时执行三个并行 job：

| job | 内容 |
| --- | --- |
| `lint` | `uv sync --frozen` + `ruff check .` + `ruff format --check .` |
| `test` | 真实 `postgres:16` / `redis:7` service 容器 + 全量 `pytest -q --cov=reportify` + 覆盖率门禁 |
| `image` | `docker compose build` → 起 migrate/api → 轮询 `/api/v1/ready` → 清理 |

约束：

- 固定 `ubuntu-24.04`、Python `3.12`、uv `0.11.19`，与 `Dockerfile` 的 `uv==` 版本一致；
  版本漂移由 `tests/unit/test_ci_workflow.py` 拦截。
- 权限只有 `contents: read`；不使用仓库 secrets，不访问真实 LLM 与 MCP 端点。
- 集成测试自己执行 `alembic upgrade head` 并清理数据，工作流不重复迁移。
- `image` job 验证「镜像可构建 + 迁移顺序 + 就绪探针」；多 worker 并发留待 M21。
- 格式由 `ruff format --check` 把关（M22），全仓已统一，不再依赖各次编辑的偶然风格。
- `image` job 用 `docker compose build` 构建共享镜像；buildx + GHA 层缓存在 M32 实测冷启动
  280s（层导出/导入 + 缓存上传），比 compose 的 89s 慢，已回退。
- `e2e` job 缓存 `~/.cache/ms-playwright`（key 绑定 `uv.lock`），命中时只补系统依赖，不重复下载浏览器。
- 覆盖率门禁见 §8（M34）；迁移可逆性由 `test_migration_roundtrip.py` 保证（M34）。
- 依赖更新由 `.github/dependabot.yml` 每周开 grouped PR（`uv` / `github-actions` / `docker`，
  上限 5 个，只开 PR 不自动合并）；配置本身由 `tests/unit/test_dependabot.py` 约束（M34）。
- 每个阶段的 PR 需附带 Spec 与验证证据（`.github/PULL_REQUEST_TEMPLATE.md`）。

---

## 9. Docker 与部署

```text
docker compose services:
  postgres  -> postgres:16
  redis     -> redis:7                        # 队列 + 事件 fan-out
  migrate   -> alembic upgrade head           # 一次性；api/worker 等它成功
  api       -> uvicorn reportify.main:app     # 管理台/API/SSE/调度 tick/清理
  worker    -> arq reportify.workers.arq_settings.WorkerSettings   # 执行 queued run（M13）
volumes:
  reportify_pg
  reportify_redis
  ./workspace:/app/workspace
  ./reports:/app/reports
```

> 单机本地开发可以只跑 `api`（`REPORTIFY_QUEUE_ENABLED=false`，进程内执行）；
> Compose 中 api 与 worker 都设为 `true`，API 只建 Run 并入队；迁移由 `migrate` 服务在两者启动前完成。

要求：

- 多阶段构建，运行镜像非 root。
- `migrate` / `api` / `worker` 共享同一镜像 `reportify:local`（可用 `REPORTIFY_IMAGE` 覆盖），
  `docker compose build` 只构建一次。
- 空白环境变量视为未配置：`REPORTIFY_DEEPSEEK_API_KEY` 为空时 api 仍可启动，`/ready` 正常，
  运行请求返回 `model_not_configured`。
- PDF 导出（M30）需要 Chromium：运行镜像安装浏览器到 `/app/.playwright`（appuser 可读），
  镜像体积增加约 450MB；缺失时端点返回 503，不影响 HTML 下载。
- `uv sync --frozen --no-dev`；依赖可复现。
- 健康检查：`/health`、`/ready`；Compose 依赖 `condition: service_healthy`。
- 默认只映射 `127.0.0.1:8000`；对外暴露需显式修改。
- 不在镜像内放置 `.env` 与凭证。

---

## 10. 可观测性

| 项 | 实现 |
| --- | --- |
| 日志 | JSON；字段 `timestamp`、`level`、`request_id`、`run_id`、`task_id`、`event`、`error_code` |
| Trace | OTel：`run`、`model_request`、`tool_call`、`connector_query` |
| 指标（可选） | run 数/时长、工具失败率、MCP 连接失败、查询超时 |
| 导出 | OTLP；未配置时 no-op |
| 隐私 | 不记录 Prompt 全文、工具参数原文、凭证、样本数据 |

Langfuse 通过 OTLP 接入属于可选验证项，不作为默认依赖。

---

## 11. 安全工程

| 项 | 措施 |
| --- | --- |
| 依赖 | `uv.lock` 锁定；定期升级；禁止未审计的传递依赖 |
| 密钥 | 环境变量 + `secret` 表加密；轮换支持 `key_version` |
| 注入 | 参数化查询、标识符 allowlist、禁止拼接 |
| XSS | Jinja2 自动转义；前端使用 `textContent` |
| CSRF | SameSite + token（Cookie 模式） |
| SSRF | 统一 URL 校验器；覆盖 MCP 与 OAuth 发现链路 |
| 路径 | 所有文件访问限制在 `workspace_dir` / `reports_dir` 根目录内 |
| 进程 | 不执行用户脚本；不启用 stdio；无 shell |
| 绑定 | 默认 `127.0.0.1`；对外必须显式配置 |

---

## 12. MVP 里程碑

| 里程碑 | 内容 | 验收 |
| --- | --- | --- |
| M0 骨架 | 配置、DB、迁移、健康检查、Workspace Loader、日志 | `uv run uvicorn` 可启动；迁移通过 |
| M1 数据层 | PostgreSQL Connector、元数据同步、Query Builder、Profiling 契约 | 只读查询、超时、行数限制、lineage 通过测试 |
| M2 Agent 主链路 | Runtime、Conversation/Task、SSE、内置工具、报告引用（占位渲染） | 一次完整 run 有事件、消息、审计、报告引用 |
| M3 MCP | Hub、发现、授权、审计、Toolset 集成 | Fake Server 上完成发现/调用/拒绝/超时 |
| M4 配置与交付 | Skills/Templates、8 个视图、Docker Compose、OTel | 本地一键启动；配置变更生效；文档与实现一致 |

**进度（2026-12-05）**：M0–M19 已实现（本机 433 项、CI 434 项测试通过，Spec 见 `mydocs/specs/`）。
M5 补齐了 07 契约的最后三处（审批、Workspace API 与审计、`/config`）；M6 补齐 Analysis Engine 的
5 个 `builtin_analysis` 工具；M7 用**单文件 ECharts 渲染器**替换了占位报告（内联 ECharts 5.5.0）；
M8 增加 `schedule` 表、Cron 解析、进程内 tick、`/schedules` API 与无人值守运行语义；
M9 增加报告版本链（`version` / `parent_report_id` / `schema`）与结构化 diff；
M10 增加 `memory` 表、词面召回注入与 `/memory` API；
M11 增加审批超时自动拒绝并续跑同一 run；
M12 增加保留期清理（advisory lock）与通知（存储 + Webhook + 顶栏徽标）；
M13 增加 `bootstrap` 统一装配、ARQ worker（`run_task`）、Redis 事件 fan-out 与 Compose worker；
M14 增加历史字符预算与确定性摘要压缩；
M15 增加 MCP OAuth 2.1（发现、动态注册、PKCE、token 加密存储与刷新）；
M16 补齐跨进程审批续跑（`resume_run`）与取消轮询；
M17 支持预注册 OAuth 私有 client（client_id + 加密 client_secret）；
M18 校正项目规则状态、`/ready` 增加 Redis 检查、Compose 增加一次性 `migrate` 服务；
M19 增加 GitHub Actions CI（`lint` + 真实 PostgreSQL/Redis 上的全量测试）与 PR 契约模板；
M20 让 migrate/api/worker 共享一个镜像，并在 CI 中构建镜像、起 Compose 栈、以 `/ready` 冒烟；
M21 把工具注册表 upsert 改为 `ON CONFLICT` 原子写，并用两个真实 arq worker 验证「同一队列、
恰好执行一次、可并发重叠」；M22 统一全仓 `ruff format` 并把它纳入 CI；M23 增加 MCP OAuth 设备码（RFC 8628）：服务端持有
`device_code` 并后台轮询，管理台显示 `user_code` 与终态；M24 增加预注册 client 的 `private_key_jwt`
（RS256 断言，私钥加密存储）；M25 增加报告回滚（把历史版本字节复制为新版本，版本链标注来源）；
M26 增加 `comparison` 报告区块（环比表，渲染时计算变化，diff 列出变化指标）；
M27 增加跨进程队列压测脚本（独立 worker 进程、吞吐与 p50/p95、恰好一次校验）；
M28 增加浏览器 E2E 冒烟（Playwright + Chromium，4 条用例，CI 独立 job）；
M29 增加管理台「长期记忆」页（新增/检索/删除，E2E 覆盖）；
M30 增加报告 PDF 导出（headless Chromium 打印、首次渲染后缓存、缺浏览器降级 503）；
M31 增加定时任务页的浏览器闭环（建任务 → 立即运行 → 运行数 → 删除）；
M32 给 e2e job 加 Playwright 浏览器缓存；Docker 层缓存实测更慢，已否决并留档；
M33 增加桌面布局回归（两视口无横向滚动、导航完整、卡片不越界）。
未做：跨主机多 worker 压测。
`docker-compose.yml` 含 migrate/api/worker/postgres/redis 五个服务。

每个里程碑结束必须更新 Spec 与本文档，记录偏差。

---

## 13. 开发流程

```bash
uv sync
cp .env.example .env
docker compose up -d postgres redis
uv run alembic upgrade head
uv run uvicorn reportify.main:app --reload   # 调度 tick 随进程启动（REPORTIFY_SCHEDULER_ENABLED）
# 可选：启用队列后，另开一个终端跑 worker
# REPORTIFY_QUEUE_ENABLED=true uv run arq reportify.workers.arq_settings.WorkerSettings
uv run pytest
uv run ruff check .
```

约定：

- 先 Spec 后实现；实现偏差回写 Spec。
- 新模块先定义 Protocol 与数据契约，再写实现。
- 修改 `08-data-model.md` 必须同时提供迁移与仓库测试。
- 不提交 `.env`、凭证、生成报告与本地数据库文件。

---

## 14. Open Questions

1. `asyncpg` 与 `psycopg 3` 的最终选择（影响取消与超时语义）。
   - **结论**（M1）：`asyncpg`；超时与取消由 Connector 层显式控制（`modules/connectors/postgres.py`）。
2. 测试容器在 Windows 本地开发环境的可用性；是否统一走 Compose。
   - **结论**：统一走 Compose——本机用 `reportify-postgres-1`（`127.0.0.1:55432`）与 Redis 容器，
     不依赖 testcontainers。证据：`tests/integration/conftest.py`（`REPORTIFY_TEST_DATABASE_URL`）。
3. ~~报告渲染器由 §12+ 实现期间，M2 的占位产物如何标记为「非最终」。~~ **已解决（M7）**：占位渲染已下线，
   报告为单文件 HTML、内联 ECharts 5.5.0；下载响应对该文件使用专属 CSP。
   - **结论**（M7）：已结案。
4. 是否需要为 `workspace/` 提供 `examples/` 初始化命令。
   - **结论**（M39）：已实现 `python -m scripts.init_workspace --root workspace`——生成
     `SOUL.md`/`USER.md`/`AGENTS.md`、一个样例 skill 与一个样例报告模板，可直接被 `WorkspaceLoader`
     解析；默认不覆盖已有文件，`--force` 才覆盖。证据：`tests/unit/test_init_workspace.py`。

