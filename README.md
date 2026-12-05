# Reportify

通用型 AI 数据分析与可视化 Agent 平台。M0–M18 已实现：数据层、Agent Runtime、MCP（OAuth 2.1，支持私有 client）、
Workspace/Skills/Templates、分析引擎、单文件 ECharts 报告与版本链、定时任务、长期记忆、清理与通知、
可选 ARQ worker 队列（含跨进程审批与取消）与上下文压缩。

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

## 文档

- 架构设计：[`docs/architecture/README.md`](docs/architecture/README.md)
- 当前任务与恢复锚点：[`mydocs/specs/`](mydocs/specs/)
- 项目规则：[`AGENTS.md`](AGENTS.md) / [`CLAUDE.md`](CLAUDE.md)
