# Reportify M23 · MCP OAuth 设备码 — Spec

> 层级：Feature Spec（MCP 授权能力）
> 依据：`AGENTS.md` §6/§8、`docs/architecture/03-mcp.md`（授权）、`07-api-and-ui.md` §5.3、
> `src/reportify/modules/mcp/oauth.py`（M15/M17）、`tests/integration/fake_oauth.py`。
> 前置：M0–M22 已实现。当前只有 authorization code + PKCE 一种授权方式；没有浏览器可回跳的场景
> （远程主机、手机、无 GUI 环境）无法完成授权。

---

## 0. 状态

| 字段 | 值 |
| --- | --- |
| Phase | `Review` |
| Status | `IMPLEMENTED`（等待用户验收） |
| Approval | 用户指令「继续」（2026-12-06），承接 2026-12-05「继续按照spec推进，按阶段自动提交pr」 |
| 任务单元 | RFC 8628 设备码：发现、发起、后台轮询、状态查询、UI、Fake AS 与测试 |
| 不包含 | `private_key_jwt`、CIBA、跨设备配对、设备码落库、多实例共享轮询状态 |

**Done Contract**：当授权服务器公布 `device_authorization_endpoint` 时，操作者可以发起设备码授权，
看到 `user_code` 与验证地址；服务端后台轮询令牌端点，批准后自动写入加密 token 并连接成功；
过期与拒绝都有明确终态；`device_code` 永远不出服务端。

---

## 1. 目标与验收

1. `OAuthDiscovery` 增加可选的 `device_authorization_endpoint`，与其它端点一样过 SSRF 校验。
2. `MCPOAuthService` 新增：
   - `start_device(server_id)`：POST 设备授权端点，保存进程内会话并启动后台轮询任务；
   - `device_status(device_id, server_id)`：返回 `pending` / `authorized` / `expired` / `error`；
   - `aclose()`：取消所有轮询任务（`close_services` 调用）。
3. 轮询遵循 RFC 8628：`authorization_pending` 继续、`slow_down` 间隔 +5s、
   `expired_token` → `expired`、`access_denied` → `error`；成功时复用 `_store_tokens` 把 token
   写进加密 `secret`，并把 server 置为 `oauth` / `connected`。
4. API：`POST /api/v1/mcp/servers/{id}/oauth/device` 与
   `GET /api/v1/mcp/servers/{id}/oauth/device/{device_id}`；都在鉴权路由下，状态按 server 过滤。
5. UI：OAuth server 行增加「设备码」按钮；面板显示 `user_code`、验证链接与终态，并轮询状态。
6. Fake AS 支持设备端点与控制开关（自动批准、拒绝、过期、`slow_down`）；
   新增 `tests/integration/test_mcp_oauth_device.py` 覆盖成功、过期、拒绝、慢速、无设备端点。
7. `ruff`、全量 pytest 全绿；PR 三个 job 全绿后合并。

---

## 2. In / Out of Scope

**In**：发现字段、设备授权发起、后台轮询、状态 API、UI 面板、Fake AS 扩展、测试与文档。

**Out**：`private_key_jwt` / `client_secret_jwt`；CIBA；设备码持久化与多实例共享；
把设备码流程用于定时空跑（无人值守仍需预先授权）；改造 authorization code 流程。

---

## 3. Research Findings

| 事实 | 结论 | 影响 |
| --- | --- | --- |
| `oauth.py` 只有 `start()`（authorization code + PKCE）与 `complete()` | 无浏览器回跳的场景不可用 | 需要第二条款 |
| `_post_token()` 在非 200 时直接抛错，丢掉了错误体 | 无法区分 `authorization_pending` 与真错误 | 抽出 `_post_token_json` 返回状态码与 JSON |
| token 存储、加密与刷新集中在 `_store_tokens` / `_access_token` | 设备码成功后可复用 | 不需要新的存储路径 |
| `close_services()` 只关 runtime / connectors / engine | 后台轮询任务需要显式取消 | 增加 `MCPOAuthService.aclose()` |
| 设备码是短期 bearer，泄漏即可被轮询冒领 | 不能下发到浏览器 | 前端只拿 `device_id` + `user_code` |
| Fake AS 已实现 metadata/register/token | 扩展设备端点是增量工作 | 测试可走真实 HTTP |

来源：`src/reportify/modules/mcp/oauth.py`、`tests/integration/fake_oauth.py`、
RFC 8628 §3.2/§3.4/§3.5（2026-12-06 查阅）。

---

## 4. Open Questions（默认决策）

| # | 问题 | 决策 |
| --- | --- | --- |
| Q1 | 如何触发设备码 | 独立端点 `POST /oauth/device`，不改动既有 `start` 契约 |
| Q2 | 会话存哪里 | 进程内字典；重启后 `404` 让操作者重新发起 |
| Q3 | 谁持有 `device_code` | 仅服务端；状态接口只返回 `user_code` 与状态 |
| Q4 | 轮询位置 | 服务端后台任务，前端 2s 轮询状态接口 |
| Q5 | `slow_down` 语义 | 间隔 +5s（RFC 8628 §3.5），不重试计数 |
| Q6 | 过期上限 | 以 AS 的 `expires_in` 为准，缺省 900s |
| Q7 | 状态保留 | 终态保留到下次发起时清理（`expires_at + 300s`） |
| Q8 | 多实例 | 单实例假设；多实例共享留作后续 |

---

## 5. Plan（Contract）

### 5.1 File Changes

| 路径 | 动作 | 内容 |
| --- | --- | --- |
| `src/reportify/modules/mcp/oauth.py` | 更新 | `device_authorization_endpoint`、`DeviceSession`、`start_device` / `device_status` / `aclose`、`_post_token_json` |
| `src/reportify/modules/mcp/schemas.py` | 更新 | `OAuthDeviceStart` / `OAuthDeviceStatus` |
| `src/reportify/api/routes/mcp.py` | 更新 | 设备码发起与状态查询两个端点 |
| `src/reportify/bootstrap.py` | 更新 | `close_services` 调用 `mcp_oauth.aclose()` |
| `src/reportify/templates/mcp.html` | 更新 | 设备码面板 |
| `src/reportify/static/views/mcp.js` | 更新 | 设备码按钮、发起、轮询、终态提示 |
| `tests/integration/fake_oauth.py` | 更新 | 设备端点、自动批准/拒绝/过期/`slow_down` |
| `tests/integration/test_mcp_oauth_device.py` | 新增 | 5 类用例 |
| `docs/architecture/03-mcp.md`、`07-api-and-ui.md`、`09-engineering.md` | 更新 | 能力与端点、进度 |
| `mydocs/specs/2026-12-06_10-55_Reportify-M23-Device-Code.md` | 新增 | 本文件 |

### 5.2 关键片段

```python
@dataclass
class DeviceSession:
    device_id: str
    server_id: UUID
    device_code: str
    user_code: str
    verification_uri: str
    verification_uri_complete: str | None
    interval: float
    expires_at: float  # time.monotonic()
    client_id: str
    token_endpoint: str
    client_secret: str | None
    status: str = "pending"
    error: str | None = None
    task: asyncio.Task | None = None
```

```json
POST /api/v1/mcp/servers/{id}/oauth/device
{"device_id": "…", "user_code": "ABCD-EFGH", "verification_uri": "https://…/device",
 "verification_uri_complete": "https://…/device?user_code=ABCD-EFGH",
 "expires_in": 900, "interval": 5, "status": "pending"}
```

### 5.3 行为细节

- 发现阶段把 `device_authorization_endpoint` 一并校验；缺失时 `start_device` 抛
  `OAuthError("authorization server does not support the device authorization grant")`。
- 发起请求体：`client_id`、可选 `scope`（沿用 `scopes_supported`）；响应缺 `device_code` /
  `user_code` / `verification_uri` 视为协议错误。
- 轮询请求体：`grant_type=urn:ietf:params:oauth:grant-type:device_code`、`device_code`、`client_id`，
  预注册私有 client 附带 `client_secret`。
- 成功路径复用 `_store_tokens` + `server.status="connected"`；失败路径把 `error` 写在会话上，
  不修改 server 状态以外的字段。
- `aclose()` 取消任务并清空字典；重复调用安全。

### 5.4 Checklist

- [ ] 1. 发现与设备授权发起。
- [ ] 2. 后台轮询与终态。
- [ ] 3. API 与 UI。
- [ ] 4. Fake AS 与测试。
- [ ] 5. 文档与状态。
- [ ] 6. 本机与 CI 验证。
- [ ] 7. PR 合并。

---

## 6. 验证方式

| 项 | 命令 / 操作 | 期望 |
| --- | --- | --- |
| 设备码成功 | `pytest tests/integration/test_mcp_oauth_device.py -q` | authorized 且 server connected |
| 过期 | 同上 | status=expired |
| 拒绝 | 同上 | status=error，error 含 access_denied |
| 慢速 | 同上 | 仍能成功（间隔被拉长） |
| 无设备端点 | 同上 | 400 |
| 全量 | `uv run pytest -q` | 全绿 |
| 静态 | `uv run ruff check .` + `ruff format --check .` | 通过 |

---

## 7. 风险与回滚

| 风险 | 缓解 |
| --- | --- |
| 后台任务泄漏 | `close_services` 调用 `aclose()`；任务自带过期上限 |
| 轮询过于频繁被 AS 限流 | 遵循 `interval` 与 `slow_down` |
| `device_code` 泄漏 | 不下发浏览器；状态接口只回 `user_code` |
| 进程重启丢会话 | 状态接口返回 404，UI 提示重新发起 |
| 回滚 | 删除设备端点、服务方法与 UI 按钮；authorization code 流程不受影响 |

---

## 8. Execute Log

| # | 动作 | 结果 |
| --- | --- | --- |
| 1 | 发现 | `OAuthDiscovery.device_authorization_endpoint` 可选字段，与其它端点同样过 SSRF 校验 |
| 2 | 服务 | `start_device` / `device_status` / `aclose`；`DeviceSession` 保存在进程内；`_post_json` 抽出以读取错误体 |
| 3 | 轮询 | `authorization_pending` 继续、`slow_down` +5s、`expired_token` → expired、`access_denied` → error；成功复用 `_store_tokens` |
| 4 | API | `POST /servers/{id}/oauth/device`、`GET /servers/{id}/oauth/device/{device_id}` |
| 5 | UI | MCP 页新增设备码面板与「设备码」按钮，2s 轮询状态并展示终态 |
| 6 | 测试 | Fake AS 增加设备端点与批准/拒绝/过期/慢速开关；`test_mcp_oauth_device.py` 6 条用例 |
| 7 | 文档 | 03 §7.4/§11.1、07 §5.3、09 §12、`docs/architecture/README.md`、README、AGENTS/CLAUDE |
| 8 | 验证 | 设备码用例 6 passed；全量 445 passed + 1 skipped；`ruff check` / `format --check` 通过 |
| 9 | PR | 分支 `feat/m23-device-code` → PR #5 → 三个 job → squash 合并 |

## 9. Verification Evidence

| 项 | 命令 / 操作 | 结果 |
| --- | --- | --- |
| 设备码用例 | `pytest tests/integration/test_mcp_oauth_device.py -q` | `6 passed in 24.95s`（成功/过期/拒绝/慢速/无端点/跨 server 404） |
| 泄漏检查 | 发起响应 JSON | 无 `device_code` 字段，只有 `device_id` 与 `user_code` |
| 静态检查 | `uv run ruff check .` | `All checks passed!` |
| 格式 | `uv run ruff format --check .` | 全仓通过（含 Spec 代码块） |
| 全量（本机） | `pytest -q`（真实 PG/Redis） | `445 passed, 1 skipped in 215.58s` |
| CI | run `47600927622`（PR #5） | `lint` / `image` success；`test` `446 passed, 2 warnings in 99.75s` |

## 10. Plan-Execution Diff

| 项 | 计划 | 实际 | 原因 |
| --- | --- | --- | --- |
| 测试条数 | 计划 5 类 | 6 条 | 追加「状态按 server 隔离」负面用例 |
| 私有 client | 计划沿用 | 设备轮询同样附带 `client_secret` | 与 authorization code 流程保持一致 |
| `_post_token` | 计划保留 | 改为基于 `_post_json` | 需要识别 `authorization_pending` 等错误码 |
| UI 轮询 | 计划 2s | 一致 | 与状态接口成本匹配 |

## 11. Review Verdict

| 轴 | 检查项 | 结论 | 证据 |
| --- | --- | --- | --- |
| Axis-1 | 目标与验收 | PASS | §1（7 条） |
| Axis-1 | 逐条验证 | PASS | §9（6 项） |
| Axis-2 | Checklist | PASS | §5.4 |
| Axis-2 | 偏差 | PASS | §10（4 项） |
| Axis-3 | 安全 | PASS | `device_code` 不出服务端；状态按 server 过滤；端点过 SSRF；token 加密存储 |
| Axis-3 | 正确性 | PASS | 真实 AS 上跑通成功/过期/拒绝/慢速四条路径 |
| Axis-3 | 可维护性 | PASS | 轮询集中在服务层；`aclose()` 随 `close_services` 释放任务 |
| Axis-3 | 未覆盖项 | PARTIAL | 多实例共享会话、`private_key_jwt` |

**Overall Verdict：PASS**。OAuth 从「只有浏览器回跳」扩展为「浏览器回跳 + 设备码」两条路径，
后端与 UI 都有可复现证据。

## 12. Gate

- 当前 `Review`，等待用户验收；PR #5 三个检查通过后 squash 合并。
- 下一阶段候选：`private_key_jwt`、报告回滚/对比、跨机器压测。
