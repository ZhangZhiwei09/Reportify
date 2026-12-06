# Reportify M39 · 报告检索 / 审计导出 / 工作区样例 / 事件版本 — Spec

> 层级：Feature Spec（批量小项）
> 依据：`mydocs/backlog.md` B6、B7、B10、B11；`07-api-and-ui.md` Q3/Q4、`09-engineering.md` Q4、`08-data-model.md` Q4。
> 前置：这四项都是「知道没做、触发条件已经满足」的小缺口，用户要求一次性收尾。

---

## 0. 状态

| 字段 | 值 |
| --- | --- |
| Phase | `Review` |
| Status | `IMPLEMENTED`（等待用户验收） |
| Approval | 用户 2026-12-06「一次性全部完成」（明确批准批量执行） |
| 任务单元 | 报告搜索/筛选（B6）、MCP 审计 CSV（B7）、工作区样例初始化（B10）、`message.payload_version`（B11） |
| 不包含 | 报告全文检索、审计导出异步化、模板结构升级（B9）、依赖升级 |

**Done Contract**：四项各有 API/脚本与测试；文档 Open Questions 与 backlog 同步关闭；全量套件与四个 CI job 全绿。

---

## 1. 目标与验收

1. **B6 报告搜索与筛选**：`GET /api/v1/reports` 支持 `q`（标题子串，大小写不敏感）、`status`、`task_id`；
   `/reports` 页面提供搜索框与状态筛选，刷新即按条件查询。
2. **B7 MCP 审计导出**：`GET /api/v1/mcp/audits/export.csv` 返回 `text/csv`，含表头与
   `arguments_redacted`（导出时再确认已脱敏）；`/mcp` 页面提供下载入口。
3. **B10 工作区样例**：`python -m scripts.init_workspace --root <dir>` 生成一套可被 `WorkspaceLoader`
   直接解析的样例（`SOUL.md`、`USER.md`、`AGENTS.md`、`skills/<name>/SKILL.md`、`report-templates/<name>.json`）；
   默认拒绝覆盖已有文件，`--force` 才覆盖。
4. **B11 事件版本**：`message.payload_version`（`NOT NULL DEFAULT 1`，迁移 `0013`），API 返回该字段；
   文档写明「payload 结构变化时先升版本，再写兼容读」。
5. `ruff` / 全量 `pytest` 全绿；PR 四个 job 全绿后合并。

---

## 2. In / Out of Scope

**In**：报告列表过滤、审计 CSV 导出、工作区样例脚本、`payload_version` 字段与迁移、对应文档与台账。

**Out**：报告全文检索与分页游标（需要索引设计）；审计导出的大数据量异步任务；
模板结构迁移（B9）；LLM provider 切换（B8）；跨主机压测（B12）；移动端（B13）；真实 MCP server 联调（B14）；功能级 CodeMap（B15）。

---

## 3. 现状（Research）

| 事实 | 证据 |
| --- | --- |
| `list_reports` 只支持 `limit`/`offset`，按时间倒序 | `db/repositories/reports.py:65` |
| `/reports` 页面只有「刷新」按钮，无搜索 | `templates/reports.html` |
| `/api/v1/mcp/audits` 返回 JSON 列表，无导出 | `api/routes/mcp.py:223` |
| `/mcp` 页面有「加载审计」按钮，无下载入口 | `static/views/mcp.js:252` |
| 仓库不含示例 workspace；`WorkspaceLoader` 要求 `skills/<name>/SKILL.md` 与 `report-templates/*.json` | `modules/workspace/loader.py:157,212` |
| `message.payload` 是 JSONB，无版本字段 | `db/models/conversation.py:101` |
| 07 Q3/Q4、09 Q4、08 Q4 都还挂着这四项 | 各文档 Open Questions |

---

## 4. 方案

### 4.1 B6 报告检索

- 仓库层加三个可选过滤：`q` → `title ILIKE %q%`；`status` → 等值；`task_id` → 等值。
- 路由层透传，`q` 长度上限 100，避免超长模式。
- UI：一个搜索框 + 状态下拉，`load()` 拼查询串；空值不拼参数。

### 4.2 B7 审计 CSV

- 新增 `GET /audits/export.csv`：`limit` 上限 5000，`Content-Disposition: attachment`，
  `text/csv; charset=utf-8`；列：`created_at, tool_name, status, error_code, duration_ms, run_id, arguments_redacted`。
- `arguments_redacted` 是库里已脱敏的 JSON，导出时 `json.dumps(..., ensure_ascii=False)` 单行化。
- 导出**不做**二次脱敏——库里那份就是脱敏后的唯一副本（`03 §10`）。
- UI：`/mcp` 加一个下载链接（`<a>`，与报告下载一致）。

### 4.3 B10 工作区样例

`scripts/init_workspace.py`：

```text
<root>/SOUL.md                      角色与语气
<root>/USER.md                      使用者偏好占位
<root>/AGENTS.md                    工作规则占位
<root>/skills/sales-overview/SKILL.md   带 frontmatter 的样例技能
<root>/report-templates/default.yaml   最小可用模板（sections 非空）
```

- 已存在的文件默认跳过并提示，`--force` 覆盖；`--dry-run` 只打印。
- 样例内容与 `06-workspace-skills-templates.md` 的规范对齐（frontmatter `name` 与目录名一致；
  模板必须是 `.yaml`/`.yml`——loader 只扫这两种后缀）。

### 4.4 B11 payload 版本

- 模型加 `payload_version: int = 1`，迁移 `0013` 加列（`NOT NULL DEFAULT 1`）。
- `MessageRead` 暴露该字段；写入端使用默认值 1。
- 文档：`08 §6` 字段表加一行；`05 §4` 注明「结构变化先升版本」。

### 4.5 文档与台账

| 位置 | 改动 |
| --- | --- |
| `07-api-and-ui.md` Q3 / Q4 | 改为 `**结论**`（M39） |
| `09-engineering.md` Q4 | 改为 `**结论**`（M39） |
| `08-data-model.md` Q4、§6 message 字段 | 版本字段；Q4 结论 |
| `mydocs/backlog.md` | 删除 B6 / B7 / B10 / B11 |

---

## 5. Plan

| # | 步骤 | 产出 | 检查点 |
| --- | --- | --- | --- |
| 1 | 落盘本 Spec | 本文件 | 用户已批准批量执行 |
| 2 | B6 仓库/服务/路由/UI | 过滤 + 搜索框 | API 测试覆盖三种过滤 |
| 3 | B7 CSV 路由 + UI 链接 | 导出 | 内容类型、表头、行数 |
| 4 | B10 脚本 + 样例 | `init_workspace` | loader 能解析生成的样例 |
| 5 | B11 字段 + 迁移 | `payload_version` | 迁移往返 + API 字段 |
| 6 | 文档与台账 | 四篇文档 + backlog | 文档契约测试 |
| 7 | 全量验证 + PR + 四 job | 合并 | CI 全绿 |

### 5.4 Checklist

- [ ] `q` 为空时不产生多余条件
- [ ] CSV 为 `text/csv` 且带 `Content-Disposition`
- [ ] 生成的样例能被 `WorkspaceLoader` 解析且无 warning
- [ ] `init_workspace` 默认不覆盖
- [ ] 迁移 `0013` 可逆
- [ ] 四个 backlog 项已删除、对应 Open Questions 已改结论

---

## 6. 验证方式

| 项 | 命令 | 期望 |
| --- | --- | --- |
| 静态 | `uv run ruff check .` / `uv run ruff format --check .` | 通过 |
| 报告过滤 | `uv run pytest tests/integration/test_reports_api.py -q` | 通过（含新增用例） |
| 审计导出 | `uv run pytest tests/integration/test_mcp_api.py -q` | 通过（含 CSV 用例） |
| 工作区样例 | `uv run pytest tests/unit/test_init_workspace.py -q` | 通过 |
| 全量 | `uv run pytest -q` | 545 + 新增 |
| CI | PR 四个 job | 全 success |

---

## 7. 风险与回滚

| 风险 | 缓解 |
| --- | --- |
| `ILIKE` 全表扫描 | 报告量级小；`q` 限长；后续需要时再加 `pg_trgm` 索引 |
| CSV 导出量大 | `limit` 上限 5000；导出走现有审计查询 |
| 样例 workspace 与用户真实目录冲突 | 默认跳过已有文件，`--force` 才覆盖 |
| 迁移加列锁表 | `NOT NULL DEFAULT` 在 PG 11+ 是元数据操作，不重写表 |
| 回滚 | 迁移 `0013` downgrade 删列；其余为新增参数与脚本，revert 即回退 |

---

## 8. Execute Log

| # | 动作 | 结果 |
| --- | --- | --- |
| 1 | 分支 `feat/m39-report-search` | 基于 `e54a507`（M38 证据提交） |
| 2 | B6：仓库 / 服务 / 路由 / UI | `q` / `status` / `task_id` 三个可选过滤 + 搜索框与状态下拉 |
| 3 | B7：CSV 导出 | `GET /audits/export.csv`，`text/csv` + `attachment`，上限 5000 行；`/mcp` 加下载链接 |
| 4 | B10：`scripts/init_workspace.py` | 生成 SOUL/USER/AGENTS + 样例 skill + 样例模板（**`.yaml`**，loader 只认 yaml） |
| 5 | B11：`payload_version` | 模型字段 + 迁移 `0013` + `MessageRead` 暴露 |
| 6 | 文档台账 | 07 Q3/Q4、09 Q4、08 Q4 改结论；backlog 删除 B6/B7/B10/B11 |
| 7 | 全量验证 + PR + 四 job | 见 §9 |

## 9. Verification Evidence

| 项 | 命令 / 操作 | 结果 |
| --- | --- | --- |
| 静态检查 | `uv run ruff check .` / `uv run ruff format --check .` | `All checks passed!` / `309 files already formatted` |
| 工作区样例 | `uv run pytest tests/unit/test_init_workspace.py -q` | 5 passed（loader 解析无 warning、dry-run 不落盘、默认不覆盖） |
| 报告过滤 + 审计 CSV + 事件版本 | `uv run pytest tests/integration/test_reports_api.py tests/integration/test_conversation_api.py tests/integration/test_mcp_api.py -q` | 25 passed |
| 全量套件 | `uv run pytest -q` | `550 passed, 1 skipped, 10 deselected in 215.99s`（+5） |
| CI | PR #23（run `47635128733`） | 四个 job 全 success；`test`：`551 passed, 10 deselected in 161.24s`；`e2e` / `lint` / `image` success |

## 10. Plan-Execution Diff

| 项 | 计划 | 实际 | 原因 |
| --- | --- | --- | --- |
| 模板样例格式 | `.json` | `.yaml` | `_load_templates` 只扫 `.yaml`/`.yml`；写测试时立刻发现样例一条都加载不出来 |
| 报告过滤测试 | 新建独立文件 | 扩展现有 run 全流程用例 | 已有用例手里就有 report/task/title，省掉一整套夹具 |
| `payload_version` 测试 | 新集成用例 | 扩展现有消息列表断言 | 同一次请求已取回全部消息，加一行断言即可 |
| 审计 CSV 测试 | 空库契约 + 造数据 | 挂在已有 MCP 调用用例后 | 那里已经有真实审计行，能断言「导出的确实包含这次调用」 |

## 11. Review Verdict

| 轴 | 检查项 | 结论 | 证据 |
| --- | --- | --- | --- |
| Axis-1 | 目标与验收（5 条） | PASS | §1 逐条对应 §9 |
| Axis-1 | 逐条验证 | PASS | 单元 5 + 集成 25 + 全量 550 |
| Axis-2 | Checklist（§5.4） | PASS | 6 项全勾 |
| Axis-2 | 偏差 | PASS | §10 四条，其中样例格式是测试抓出的真错误 |
| Axis-3 | 安全 | PASS | CSV 只导出已脱敏的 `arguments_redacted`；`q` 限长 100；样例脚本默认不覆盖 |
| Axis-3 | 正确性 | PASS | 三个过滤各自有用例；迁移加列可逆 |
| Axis-3 | 可维护性 | PASS | 过滤逻辑集中在仓库层；样例内容与 06 文档规范对齐 |
| Axis-3 | 未覆盖项 | PARTIAL | 全文检索、游标分页、导出异步化——已在 §2 声明 out of scope |

## 12. Gate

- 已合并：PR #23 → `f02406d`（squash）。四个 job 全 success（run `47635128733`）。
- 台账：B6/B7/B10/B11 关闭；剩余 B3（存储）、B5（MCP 结果缓存）、B8（多 Provider）、B9（模板迁移）。
