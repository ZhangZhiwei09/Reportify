# Reportify

通用型 AI 数据分析与可视化 Agent 平台。M0–M30 已实现：数据层、Agent Runtime、MCP（OAuth 2.1，支持私有 client、设备码与 `private_key_jwt`）、
Workspace/Skills/Templates、分析引擎、单文件 ECharts 报告（含对比区块、PDF 导出）与版本链（含回滚与结构化 diff）、定时任务、长期记忆（含管理页）、清理与通知、
可选 ARQ worker 队列（含跨进程审批、取消与多 worker 并发）与上下文压缩、GitHub Actions CI、统一格式化。

## 快速开始

```bash
cp .env.example .env
docker compose -f docker-compose.dev.yml up -d
uv sync
uv run alembic upgrade head
uv run uvicorn reportify.main:app --reload
```

健康检查：

```bash
curl http://127.0.0.1:8000/api/v1/health
curl http://127.0.0.1:8000/api/v1/ready
```

## 验证

```bash
uv run ruff check .
uv run pytest
```

浏览器 E2E（Playwright + Chromium，会启动真实服务并用脚本模型）：

```bash
uv run playwright install chromium
uv run pytest -m e2e tests/e2e
```

跨进程队列压测（需要本地 PostgreSQL/Redis，使用延迟脚本模型，不调用真实 LLM）：

```bash
uv run python -m scripts.stress_queue --workers 3 --runs 24
```

输出吞吐、p50/p95 与「恰好一次」校验；任一 run 失败或事件计数异常时退出码非 0。

CI（`.github/workflows/ci.yml`）在每次 push 与 PR 上执行同样的检查：`lint` job 跑 `ruff check`，
`test` job 用真实 `postgres:16` + `redis:7` 服务容器跑全量 pytest，`image` job 构建镜像、
起 Compose 栈并轮询 `/api/v1/ready`。

镜像与部署冒烟（需要 Docker）：

```bash
docker compose build
docker compose up -d postgres redis migrate api
curl http://127.0.0.1:8000/api/v1/ready
docker compose down -v
```

## 文档

- 架构设计：[`docs/architecture/README.md`](docs/architecture/README.md)
- 当前任务与恢复锚点：[`mydocs/specs/`](mydocs/specs/)
- 项目规则：[`AGENTS.md`](AGENTS.md) / [`CLAUDE.md`](CLAUDE.md)
