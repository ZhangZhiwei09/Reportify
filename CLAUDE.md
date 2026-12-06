# CLAUDE.md

> Claude Code 项目入口。完整规则见 [AGENTS.md](AGENTS.md)；两者冲突时以 `AGENTS.md` 与最新 Spec 为准。  
> 最后更新：2026-12-06。

---

## 项目

Reportify：通用型 AI 数据分析与可视化 Agent 平台。架构设计 V3 已完成，M0–M41 已实现（数据层、Runtime、MCP/OAuth（含设备码与 `private_key_jwt`）、报告与版本链（含回滚、对比区块、PDF 导出、离线复现、检索筛选）、调度、记忆与记忆管理页、清理/通知、worker 队列、上下文压缩与存储压缩、CI（含缓存）、镜像冒烟、多 worker 并发与压测、浏览器 E2E（桌面 + 手机）与布局回归、格式化基线、工程门禁、文档资产（项目图 + 功能图）、Profiling 脱敏、备份与恢复、审计导出、工作区样例、事件版本、模板版本门、依赖升级策略）。测试基线 563 passed + 1 skipped（Windows 本机）；CI（Ubuntu）564 passed；浏览器 E2E 12 passed；覆盖率门禁 91%，整体 87%。

## 必读

1. `docs/architecture/README.md` — 架构索引。
2. `docs/architecture/08-data-model.md` — 字段与实体真相源。
3. `mydocs/specs/` 最新 Spec — 当前任务与恢复锚点。
4. `mydocs/codemap/` — 代码地形图：先读哪里、改这里牵动谁、怎么验证。
5. `mydocs/backlog.md` — 明确不做的条目与触发条件（架构文档的 `**Backlog**：Bn` 指向这里）。
6. `prompt.md` — 原始需求，**在 §11.2 截断**，§12+ 缺失。

## 工作方式（SDD-RIPER-ONE）

- 先复述目标、任务单元、边界与验证方式。
- 未落盘 Spec，不写业务代码。
- 进入 Execute 前必须收到精确字样 `Plan Approved`。
- 默认单项执行；用户说 `全部` 才批量。
- 偏差、验证结论与用户决策回写 Spec。
- 完成必须有证据；不得自行宣布完成。

## 边界

- 架构文档只覆盖 `prompt.md` §1–§11；§12+ 已实现，细节在 `mydocs/specs/`，不扩展为独立架构文档。
- 不做多租户、RBAC、微服务、React/TypeScript。
- LLM 不生成可执行 SQL/Python/JS；数据源默认只读；工具默认拒绝。
- 不启用 MCP stdio；不执行用户脚本。
- 报告只接受 Pydantic 校验后的 Report Schema。

## 技术基线（2026-11-21）

Python 3.12、FastAPI、SQLAlchemy 2.0 async、Pydantic v2、Alembic、uv、PydanticAI v2（2.71.x）、DeepSeek `deepseek-flash` / `deepseek-v4-pro`、Pandas、PostgreSQL、Redis、ARQ、Jinja2、ECharts、MCP Streamable HTTP（FastMCP）、OpenTelemetry。

**禁止**：`deepseek-chat` / `deepseek-reasoner`、PydanticAI V1 类名（`MCPServer*`、`OpenAIModel`）、`Agent(usage_limits=)`、`MCPToolset(tool_filter=/prefix=)`。

## 文档与验证

- 中文正文；标识符英文；每篇架构文档保持固定结构。
- 跨文档字段/事件/状态以 `08-data-model.md` 为准。
- 外部事实注明来源与核查日期；未证实项标 `未确认`。
- 新增/改名 `Settings` 字段必须同步 `.env.example`（`tests/unit/test_env_example.py` 双向校验）。
- 迁移必须可逆（`test_migration_roundtrip.py` 跑 `upgrade → downgrade base → upgrade`）。
- 覆盖率门禁：security + runtime + SSRF + Query Builder ≥70%，CI 的 `coverage report --fail-under=70` 强制。
- 架构文档的 Open Questions 每条必须有 `**结论**` / `**Backlog**` / `**待 PoC**`（`tests/unit/test_architecture_docs.py`）；
  `**Backlog**：Bn` 必须能在 `mydocs/backlog.md` 找到。
- 没有测试、日志或用户验收，不得宣布完成。

## 恢复

新会话先读 `docs/architecture/README.md` 与最新 Spec，运行 `git status`，复述目标与下一步。**不要执行 `git clean`。**
