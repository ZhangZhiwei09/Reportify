# 07 · API 与管理台

> 依赖：`05-conversation-task.md`、`03-tooling-and-mcp.md`、`06-workspace-skills-templates.md`。  
> 前端约束：Jinja2 + 原生 HTML/CSS/JavaScript，不引入 React / TypeScript / 构建链。

---

## 1. Purpose

定义管理台与后端之间的契约：路由、事件流、错误模型、页面职责。目标是让 8 个视图（既有 5 个 + 配置 3 个）都能由同一套 API 驱动，并保持实现轻量。

---

## 2. Non-Goals

- 不做报告内追问、在线筛选、图表下钻。
- 不做复杂 RBAC；单用户本地模式。
- 不做前端 SPA 路由与状态管理库。
- 不做定时任务的通知与依赖编排（仅 Cron + 单任务）。

---

## 3. API 约定

| 项 | 约定 |
| --- | --- |
| Base | `/api/v1` |
| 格式 | JSON；时间 ISO 8601 UTC；ID 为 UUID |
| 分页 | 列表用 `limit` + `offset`；消息用 `after_sequence` 游标 |
| 幂等 | 创建 Run 支持 `Idempotency-Key` |
| 版本 | 路径版本；破坏性变更升 `v2` |
| 内容类型 | `application/json`；SSE 为 `text/event-stream` |

### 3.1 错误模型

```json
{
  "type": "https://reportify.local/errors/conversation-busy",
  "title": "Conversation is busy",
  "status": 409,
  "code": "conversation_busy",
  "detail": "该会话已有运行中的任务，请等待或取消。",
  "retryable": false,
  "instance": "/api/v1/conversations/..."
}
```

稳定错误码：`invalid_argument`、`unauthorized`、`forbidden`、`not_found`、`conflict`、`conversation_busy`、`validation_failed`、`rate_limited`、`dependency_unavailable`、`internal_error`。

---

## 4. 认证与安全头

| 项 | MVP |
| --- | --- |
| 绑定地址 | 默认 `127.0.0.1`；对外暴露必须显式配置 |
| 认证 | 可选 `REPORTIFY_AUTH_TOKEN` Bearer；默认本地无认证 |
| CSRF | Cookie 模式使用 SameSite=Lax + CSRF token；Token 模式不依赖 Cookie |
| CSP | `default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'` |
| 缓存 | 敏感接口 `Cache-Control: no-store` |
| 脱敏 | 凭证字段永不返回；错误信息不含连接串 |

---

## 5. 路由组

### 5.1 会话与任务

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/conversations` | 会话列表，按 `last_message_at` |
| POST | `/conversations` | 创建会话 |
| GET | `/conversations/{id}` | 会话详情 |
| PATCH | `/conversations/{id}` | 重命名 / 归档 |
| GET | `/conversations/{id}/messages` | 消息分页（`after_sequence`） |
| POST | `/conversations/{id}/messages` | 写入用户消息，创建/选择 Task，启动 Run |
| GET | `/conversations/{id}/tasks` | 会话内任务列表 |
| GET | `/tasks/{id}` | 任务详情（计划、数据源、报告） |
| POST | `/tasks/{id}/runs` | 在同一任务下启动新 Run |
| GET | `/runs/{id}` | 运行状态与用量 |
| GET | `/runs/{id}/events` | SSE 事件流（支持重放） |
| POST | `/runs/{id}/cancel` | 取消（幂等） |
| GET | `/runs/{id}/approvals` | 待审批工具调用 |
| POST | `/runs/{id}/approvals/{approval_id}` | 允许 / 拒绝 |

> 实现注记（2026-11-28，M8）：`POST /tasks/{id}/runs` 支持 `Idempotency-Key` 头；
> 同键重试返回原 Run，不新建行。

### 5.1.1 定时任务（M8）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/schedules` | 定时任务列表（含 `run_count`） |
| POST | `/schedules` | 创建（`task_id` + 5 字段 `cron` + `timezone`） |
| GET | `/schedules/{id}` | 详情（上次/下次执行、最近状态） |
| PATCH | `/schedules/{id}` | 改期 / 启停 / 改名 |
| DELETE | `/schedules/{id}` | 删除（历史 Run 保留） |
| POST | `/schedules/{id}/run` | 立即派发一次（`trigger=api`，202 + Run） |
| GET | `/schedules/{id}/runs` | 该定时任务产生的 Run |

> 2026-11-28（M8）：创建时校验 Cron 与时区，永不触发的表达式返回 `400 invalid_argument`；
> 同一 `(task_id, cron, timezone)` 重复创建返回 `409 conflict`。

### 5.2 数据源

> 实现注记（2026-11-22，M5）：§5.1–§5.5 的路由已全部落地。审批接口的 `decision` 取
> `approve`/`deny`；全部待批项决策后同一个 run 续跑（`waiting_approval → running → succeeded`）。
> `/runs/{id}/events` 在 run 处于 `waiting_approval` 时保持连接（不发终态事件）。
> 分析工作台已实现审批卡片：收到 `approval_required` 事件后展示工具名、风险与「批准/拒绝」按钮，
> 提交后调用审批接口并在全部决策后继续执行（§8.1 第 6 步）。

**POST 消息请求体**：

```json
{
  "content": "分析最近 30 天数据趋势",
  "task_id": null,
  "skill_names": ["sales-analysis"],
  "template_name": "executive-report"
}
```

响应：

```json
{ "message_id": "...", "task_id": "...", "run_id": "..." }
```

### 5.2 数据源

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET/POST | `/data-sources` | 列表 / 创建 |
| GET/PATCH/DELETE | `/data-sources/{id}` | 详情 / 更新 / 删除 |
| POST | `/data-sources/{id}/test` | 连接测试 |
| POST | `/data-sources/{id}/sync` | 结构同步 |
| GET | `/data-sources/{id}/tables` | 表列表 |
| GET | `/data-sources/{id}/tables/{table}/columns` | 字段列表 |
| PATCH | `/data-sources/{id}/columns/{column_id}` | 展示名、单位、描述、标签 |
| POST | `/data-sources/{id}/columns/reprofile` | 重新统计 |

### 5.3 MCP

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET/POST | `/mcp/servers` | 列表 / 添加 |
| GET/PATCH/DELETE | `/mcp/servers/{id}` | 详情 / 更新 / 删除 |
| POST | `/mcp/servers/{id}/test` | 连接测试 |
| POST | `/mcp/servers/{id}/discover` | 刷新工具 |
| GET | `/mcp/servers/{id}/tools` | 工具与授权状态 |
| PUT | `/mcp/tools/{tool_id}/grant` | 设置授权与风险等级 |
| DELETE | `/mcp/tools/{tool_id}/grant` | 撤销授权 |
| GET | `/mcp/audits` | 调用审计（按 Server/工具/状态过滤） |
| POST | `/mcp/servers/{id}/oauth/start` | 启动 OAuth 授权，返回同意 URL（同时设置签名 state Cookie） |
| POST | `/mcp/servers/{id}/oauth/device` | 启动设备码授权，返回 `user_code` 与验证地址（M23） |
| GET | `/mcp/servers/{id}/oauth/device/{device_id}` | 查询设备码状态：`pending`/`authorized`/`expired`/`error` |
| GET | `/mcp/oauth/callback` | 浏览器回调：校验 state → 交换 token → 303 回 `/mcp`（**不需要 Bearer**） |

> `oauth/callback` 是唯一绕过 `require_auth` 的 API 路由：浏览器跳转带不了 Bearer。
> 它以 HMAC 签名 state + HttpOnly SameSite=Lax Cookie 作为授权证明，10 分钟过期。
> 创建/更新 Server 体可选 `oauth_client_id` 与 `oauth_client_secret`（预注册私有 client，M17）；
> 只给 secret 不给 client_id 返回 422，非 oauth 类型带这两个字段同样 422。

### 5.4 Workspace / Skills / Templates

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/workspace/files` | 文件清单与 hash |
| GET | `/workspace/files/{path}` | 只读查看（大小限制） |
| POST | `/workspace/reload` | 重新扫描 |
| GET | `/workspace/audits` | 加载/拒绝记录 |
| GET | `/skills` | Skill 索引 |
| GET | `/skills/{name}` | Skill 详情与全文 |
| POST | `/skills/{name}/validate` | 校验 frontmatter |
| GET | `/report-templates` | 模板索引 |
| GET | `/report-templates/{name}` | 模板详情 |
| POST | `/report-templates/{name}/validate` | 校验 YAML 与 block |

### 5.5 报告与系统

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/reports` | 报告列表（含 `version` / `parent_report_id`） |
| GET | `/reports/{id}` | 元数据与 lineage |
| GET | `/reports/{id}/revisions` | 版本链（升序，含版本号与生成时间） |
| GET | `/reports/{id}/diff` | 与上一版（或 `?against=<id>`）的结构化差异 |
| POST | `/reports/{id}/rollback` | 把指定版本重新发布为当前版本（M25，`{"version": N}`） |
| GET | `/reports/{id}/download` | 下载 HTML（路径校验） |
| GET | `/reports/{id}/pdf` | 导出 PDF（Chromium 打印，首次渲染后缓存；缺浏览器时 503，M30） |
| GET | `/health` | 存活 |
| GET | `/ready` | 依赖就绪（PG；启用队列时含 Redis），响应含 `database` / `redis` 分项 |
| GET | `/config` | 非敏感能力与版本 |

### 5.6 长期记忆（M10）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/memory` | 列表（可按 `scope` / `conversation_id` 过滤） |
| POST | `/memory` | 新增（global 或 conversation 作用域） |
| GET | `/memory/search` | 词面召回：`q` + 可选 `conversation_id` + `limit` |
| DELETE | `/memory/{id}` | 删除 |

> `POST` 的 `scope=conversation` 必须带存在的 `conversation_id`（否则 404）；`scope=global` 不得带 `conversation_id`（422）。

### 5.7 通知与运维（M12）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/notifications` | 通知列表（`unread_only`、`limit`、`offset`） |
| GET | `/notifications/unread-count` | 未读数（顶栏徽标轮询） |
| POST | `/notifications/{id}/read` | 标记单条已读 |
| POST | `/notifications/read-all` | 全部已读 |
| POST | `/maintenance/run` | 立即执行一次保留期清理，返回各表删除数 |

> 通知来源：`run_failed` / `run_timed_out` / `approval_required` / `report_generated` /
> `schedule_skipped` / `schedule_failed`。配置 `REPORTIFY_NOTIFY_WEBHOOK_URL` 后同时 POST 到该地址
> （过 SSRF 校验、5s 超时、失败只记 `delivery_error`）；Webhook 地址本身不出现在 `/config`。

---

## 6. SSE 事件契约

```http
GET /api/v1/runs/{run_id}/events
Accept: text/event-stream
Last-Event-ID: 42
```

```text
id: 43
event: tool_call
data: {"tool_call_id":"...","tool_name":"query_dataset","args_redacted":{...},"status":"started"}

id: 44
event: tool_result
data: {"tool_call_id":"...","status":"succeeded","duration_ms":820,"summary":"..."}
```

规则：

- `id` 为 `run_event.sequence`；客户端断线后带 `Last-Event-ID` 重放。
- 每 15 秒发送注释心跳 `: keep-alive`。
- 终态事件（`run_completed` / `error`）后关闭连接。
- 事件类型与 `run_event.event_type` 一致，不另造协议。
- 审批事件携带 `approval_id`、`tool_name`、`risk`、`args_redacted`；不发送完整结果。

> 实现注记（2026-12-02，M13）：run 可能在 arq worker 进程执行。事件仍先写 `run_event`，
> 再经 Redis Pub/Sub（`reportify:run:<id>`）转发到 API 进程的 broker；SSE 先 replay 数据库、
> 再消费本地队列（队列里可能同时有本地与远端事件，按 `sequence` 去重）。
> `QUEUE_ENABLED=false` 时只有进程内 broker，行为与之前一致。

---

## 7. 管理台视图

### 7.1 既有 5 个视图

| 视图 | 关键内容 | 数据来源 |
| --- | --- | --- |
| 分析工作台 | 会话流、Agent 执行过程、产物卡片、输入框 | conversations / messages / runs SSE |
| 报告库 | 报告列表、版本、类型、数据源、样本量、状态、查看/下载、PDF 导出、版本链与对比、回滚到历史版本 | reports + `/reports/{id}/revisions`、`/diff`、`/rollback`、`/pdf` |
| 定时任务 | Cron、时区、启停、上次/下次执行、运行数；新建表单 | schedules API；「立即运行」调 `/schedules/{id}/run` |
| 数据源 | 连接卡片、只读模式、Schema、表、同步 | data-sources |
| 字段元数据 | 类型徽章、展示名、单位、标签、描述 | columns |

### 7.2 新增 3 个配置视图

| 视图 | 关键内容 |
| --- | --- |
| MCP Servers | Server 列表、添加/编辑、测试、工具列表、逐工具授权、OAuth 授权按钮、设备码授权、审计入口 |
| Skills | 索引、详情、校验、重新加载、引用工具提示 |
| Report Templates | 索引、详情、校验、重新加载、允许的 block 类型 |

### 7.3 长期记忆视图（M29）

| 视图 | 关键内容 | 数据来源 |
| --- | --- | --- |
| 长期记忆 | 新增（内容 + 类型，写全局）、词面检索、列表与删除 | `/memory`、`/memory/search`、`DELETE /memory/{id}` |

### 7.4 页面结构

```text
templates/
├── layout.html              # 侧边栏、顶栏、CSP meta
├── analysis.html            # 分析工作台
├── reports.html             # 报告库
├── scheduler.html           # 定时任务
├── sources.html             # 数据源
├── metadata.html            # 字段元数据
├── mcp.html                 # MCP Servers
├── skills.html              # Skills
└── templates.html           # Report Templates
static/
├── app.css
├── api.js                   # fetch 封装、错误处理
├── stream.js                # EventSource 封装
└── views/*.js               # 每个页面的轻量逻辑
```

> 实现注记（2026-11-22，M4）：以上文件已按此结构落地。页面由 FastAPI 直接返回 Jinja2 骨架
> （`GET /analysis` … `GET /templates`，`/` 302 到 `/analysis`），静态资源挂在 `/static`；
> 数据一律由 `static/views/*.js` 调 API 后用 `textContent` 写入，因此 CSP 可保持
> `script-src 'self'`（无内联脚本、无 `unsafe-eval`）。定时任务视图（M8）同此模式：列表、创建、
> 启停与「立即运行」全部经由 `/schedules` API，页面本身只含骨架与表单。
> 顶栏通知徽标（M12）由 `/static/notify.js` 注入：30s 轮询未读数，展开最近 10 条，不新增页面。

---

## 8. 关键交互

### 8.1 分析工作台

1. 用户输入 → `POST /messages` → 获得 `run_id`。
2. 打开 `EventSource` 订阅 `/runs/{id}/events`。
3. 执行面板按事件追加步骤；工具调用显示名称、耗时、状态。
4. 终态后拉取 `/tasks/{id}` 与报告链接。
5. 用户可随时 `POST /cancel`；按钮变为「已取消」。
6. 写工具需要审批时，弹出审批卡片；提交后继续同一 Run。

### 8.2 数据源配置

1. 填写连接信息 → `POST /test`（不保存也可测试）。
2. 保存 → `POST /data-sources`。
3. `POST /sync` 发现表与字段。
4. 在字段元数据页编辑展示名/单位/标签；标签只影响展示。

### 8.3 MCP 配置

1. 添加 Server → `POST /mcp/servers`。
2. `POST /test`：SSRF 校验 → 连接 → 发现工具。
3. 工具默认无授权；逐个设置风险等级与 grant。
4. 写/破坏性工具显示显式警告。
5. 审计页可按工具查看调用记录。

---

## 9. 前端实现约束

- 无构建步骤：静态文件直接由 FastAPI 挂载。
- 所有动态文本使用 `textContent` 或转义，禁止把不可信内容拼进 `innerHTML`。
- EventSource 只读；写操作走 `fetch`。
- 表单提交使用标准 HTML，JS 渐进增强。
- 响应式布局遵循既有设计 demo 的断点与配色变量。
- 报告页面自带 ECharts 脚本与数据，不依赖管理台运行时。

> 实现注记（2026-11-28，M7）：报告是**单文件 HTML**，内联 ECharts 5.5.0（vendored，Apache-2.0），
> 图表用 `echarts.init` 渲染，并在 `<details>` 里保留表格数据供无脚本环境查看。为支持内联，
> `GET /api/v1/reports/{id}/download` 使用报告专属 CSP（`script-src 'unsafe-inline'`），
> 管理台页面仍保持严格 CSP。报告体积约 1 MB（ECharts 内联所致）。

---

## 10. Failure Modes

| 场景 | 表现 | 处理 |
| --- | --- | --- |
| SSE 断线 | 执行面板停止 | 自动重连并带 `Last-Event-ID`；仍失败则轮询 `/runs/{id}` |
| 会话忙 | 409 | UI 提示等待或取消 |
| 连接测试失败 | 错误卡片 | 展示脱敏原因与建议 |
| 工具授权过期 | 运行中 403 | 事件提示重新授权 |
| 报告文件缺失 | 下载 404 | 展示 lineage 与重新生成入口 |
| 大文件下载 | 内存压力 | 流式响应，限制并发 |

---

## 11. Open Questions

1. 是否需要在 MVP 提供简易登录页，还是仅靠本地绑定 + 可选 Token？
   - **结论**（M5/M18）：不做登录页；本地绑定 + 可选 `REPORTIFY_AUTH_TOKEN` 请求头。
     证据：`api/deps.py`、`tests/integration/test_auth_and_recovery.py`。
2. ~~定时任务的创建/编辑 UI 是否在 §12+ 一并设计？~~ 已在 M8 落地（`/scheduler` + `/schedules`）。
   - **结论**（M8）：已结案。
3. MCP 审计页是否需要导出 CSV？
   - **结论**（M39）：已实现 `GET /api/v1/mcp/audits/export.csv`（`text/csv` + `Content-Disposition`，
     上限 5000 行，导出的是已脱敏的 `arguments_redacted`），`/mcp` 页有下载入口。
4. 报告库的搜索与筛选需要支持到什么粒度？
   - **结论**（M39）：标题子串（`q`，大小写不敏感，限长 100）+ 状态 + `task_id` 三个过滤，
     `/reports` 提供搜索框与状态下拉。全文检索与游标分页未做。
     证据：`db/repositories/reports.py`、`tests/integration/test_reports_api.py`。

