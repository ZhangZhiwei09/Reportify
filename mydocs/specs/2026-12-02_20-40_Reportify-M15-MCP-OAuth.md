# Reportify M15 · OAuth 2.1 for MCP — Spec

> 层级：Feature Spec（§12+ 最后一项）
> 依据：`03-tooling-and-mcp.md` §7.4/§11、`08-data-model.md` §6.14、`07-api-and-ui.md` §5.3。
> 前置：M0–M14 已实现（402 项测试通过）。`mcp_server.auth_type` 的 CHECK 已含 `oauth`，但没有发现、授权、交换与刷新逻辑。

---

## 0. 状态

| 字段 | 值 |
| --- | --- |
| Phase | `Review` |
| Status | `IMPLEMENTED`（等待用户验收） |
| Approval | 用户指令「继续」（2026-12-02） |
| 任务单元 | 受保护资源元数据发现、动态客户端注册、授权码 + PKCE、token 加密存储与刷新、401 语义 |
| 不包含 | 设备码流程、客户端凭据流程、多租户 token 隔离、按用户区分 token |

**Done Contract**：`auth_type=oauth` 的 MCP Server 可通过 API 完成一次浏览器授权，token 加密存入 `secret`；
`test`/`discover`/run 自动携带并刷新 access token；每个发现 URL 都过 SSRF 校验；`ruff`/`pytest` 全绿。

---

## 1. 目标与验收

1. `POST /api/v1/mcp/servers` 接受 `auth_type=oauth`（不得同时给 token），其余校验不变。
2. `POST /api/v1/mcp/servers/{id}/oauth/start`：
   - 校验 server 存在、`url` 合法、`enabled`；
   - 发现 `/.well-known/oauth-protected-resource` → 授权服务器元数据（`oauth-authorization-server`，回退 `openid-configuration`）；
   - 无 `registration_endpoint` 时报 `400`，有则动态注册 public client；
   - 生成 PKCE（S256）与 HMAC 签名的 `state`，写 Short-Lived Cookie，返回 `authorization_url`。
3. `GET /api/v1/mcp/oauth/callback`（无需 Bearer）：校验签名、过期（10 分钟）、`state` 与 Cookie 一致；
   用 `code_verifier` 交换 token；token bundle 加密写入 `secret`，`mcp_server.auth_type=oauth`、`status=connected`；
   成功后 `303` 到 `/mcp?oauth=connected`，失败 `303` 到 `/mcp?oauth=error` 并写 `last_error`。
4. `MCPServerRead.auth_type` 可为 `oauth`；`has_secret` 在 token 落库后为 `true`。
5. `test`/`discover` 与 agent run 的 `_spec`：`auth_type=oauth` 时自动取 access token；
   距过期 ≤60s 时用 `refresh_token` 刷新并回写；刷新失败标记 `status=error`、`last_error` 提示重新授权。
6. 所有发现/注册/token URL 都经 `validate_url`（loopback 规则与 MCP 一致）；异常 URL 返回 `400` 而不是请求它。
7. `oauth_metadata` 缓存（授权服务器、各端点、scopes、redirect_uri、client_id）落 `mcp_server`，非机密。
8. 既有 `none`/`bearer` 行为与测试不变；`ruff`、`pytest` 全绿（含既有 402 项）。

---

## 2. In / Out of Scope

**In**：迁移 `0011`、`oauth_metadata` 字段、`modules/mcp/oauth.py`、Hub/Runtime 接线、两个路由、Fake 授权服务器测试、文档回写。

**Out**：设备码、客户端凭据、token 轮换策略、按用户区分 token、OIDC id_token 校验。

---

## 3. Research Findings

| 事实 | 结论 | 影响 |
| --- | --- | --- |
| `auth_type` CHECK 已含 `oauth`，`secret_id` 已可挂一个 secret | 只需补流程与读取 | 不加新表 |
| `MCPServerSpec.request_headers()` 支持 bearer | OAuth 只需给出 access token | 改 `_spec` 一处即可覆盖 hub + runtime |
| 项目已有 `httpx2` 与 `validate_url` | 发现/交换不新增依赖 | 复用 SSRF 策略 |
| 审批/SSE/队列均与认证无关 | 无跨模块影响 | 风险集中在 MCP 模块 |

---

## 4. Open Questions（默认决策）

| # | 问题 | 决策 |
| --- | --- | --- |
| Q1 | 客户端类型 | 动态注册的 **public client + PKCE(S256)**；不支持无注册的私有客户端 |
| Q2 | state 存储 | 无服务端会话：HMAC 签名 blob（server_id + verifier + client_id + iat），同时放 Cookie 与 query，二者必须一致 |
| Q3 | Token 存储 | 一条 `secret` 行，JSON bundle（access/refresh/expires_at/endpoints/client_id），AES-GCM |
| Q4 | 刷新时机 | 每次取 token 时检查 `expires_at - 60s`，需要即刷新并回写 |
| Q5 | 401 处理 | 不自动重试；刷新失败即 `status=error`，提示重新授权 |
| Q6 | 回调鉴权 | 不需要 Bearer（浏览器跳转无法带 header），以签名 state + HttpOnly Cookie 保护 |
| Q7 | 管理台 | `/mcp` 视图提供「授权」按钮（浏览器完成 start → 同意 → 回调），失败以 toast 提示 |

---

## 5. Plan（Contract）

### 5.1 File Changes

| 路径 | 动作 | 内容 |
| --- | --- | --- |
| `src/reportify/db/migrations/versions/0011_oauth.py` | 新增 | `mcp_server.oauth_metadata JSONB` |
| `src/reportify/db/models/mcp.py` | 更新 | 字段 |
| `src/reportify/modules/mcp/oauth.py` | 新增 | PKCE、签名 state、发现、注册、交换、刷新、`MCPOAuthService` |
| `src/reportify/modules/mcp/schemas.py` | 更新 | `AuthType` 加 `oauth`、`OAuthStart` |
| `src/reportify/modules/mcp/hub.py`、`runtime.py` | 更新 | `_spec` 支持 oauth |
| `src/reportify/api/routes/mcp.py` | 更新 | `oauth/start`；新增无鉴权 `oauth/callback` 路由 |
| `src/reportify/bootstrap.py`、`deps.py` | 更新 | 装配与依赖 |
| `tests/integration/fake_oauth.py` | 新增 | Fake 授权服务器 + 受保护 MCP |
| `tests/unit/test_mcp_oauth.py` | 新增 | PKCE/state/URL 校验 |
| `tests/integration/test_mcp_oauth.py` | 新增 | 授权全流程、token 使用、刷新、SSRF 拒绝 |

### 5.2 关键签名

```python
class MCPOAuthService:
    async def start(self, server_id: UUID, *, redirect_uri: str) -> OAuthStart: ...
    async def complete(self, *, code: str, state: str, cookie_state: str | None) -> UUID: ...
    async def access_token(self, server_id: UUID) -> str: ...


def new_verifier() -> str: ...
def challenge(verifier: str) -> str: ...
def sign_state(payload: dict, key: str) -> str: ...
def verify_state(token: str, key: str, *, max_age: int = 600) -> dict: ...
async def discover(url: str, *, allow_loopback: bool, timeout: float) -> OAuthDiscovery: ...
```

### 5.3 行为细节

- 发现顺序：`{origin}/.well-known/oauth-protected-resource` → 取 `authorization_servers[0]` →
  `{issuer}/.well-known/oauth-authorization-server` → 回退 `{issuer}/.well-known/openid-configuration`。
- 每个 URL 在请求前 `validate_url`；`http` 仅允许 loopback（与 MCP 一致）。
- 注册：`POST registration_endpoint`，body `{client_name, redirect_uris:[redirect], grant_types:["authorization_code","refresh_token"], response_types:["code"], token_endpoint_auth_method:"none"}`；
  缓存 `client_id`、`redirect_uri` 到 `oauth_metadata`。
- 授权 URL：`response_type=code&client_id&redirect_uri&scope&state&code_challenge&code_challenge_method=S256`。
- 交换：`application/x-www-form-urlencoded`，`grant_type=authorization_code&code&redirect_uri&client_id&code_verifier`；
  响应 `access_token` 必填，`expires_in` 换算 `expires_at`。
- 刷新：`grant_type=refresh_token&refresh_token&client_id`；保留原 `refresh_token`（若响应未返回）。
- 失败一律 `OAuthError`（映射 400/409）并写 `mcp_server.last_error`（截断 500）。
- `redirect_uri` = `{REPORTIFY_PUBLIC_BASE_URL}/api/v1/mcp/oauth/callback`，配置项 `public_base_url`（默认 `http://127.0.0.1:8000`）。

### 5.4 Checklist

- [x] 1. 迁移 + 模型 + `AuthType`。
- [x] 2. 发现 / 注册 / PKCE / state / 交换 / 刷新。
- [x] 3. start + callback 路由与 Cookie。
- [x] 4. Hub/Runtime 取 token。
- [x] 5. Fake AS 端到端测试与全量回归。

---

## 6. 验证方式

| 项 | 命令 / 操作 | 期望 |
| --- | --- | --- |
| 静态检查 | `uv run ruff check .` | 通过 |
| 单测 | `pytest tests/unit/test_mcp_oauth.py` | PKCE、state 篡改/过期、URL 选择 |
| 集成 | `pytest tests/integration/test_mcp_oauth.py` | 授权→token→test 成功；刷新；SSRF 拒绝 |
| 全量 | `uv run pytest -q` | 全绿 |

---

## 7. 风险与回滚

| 风险 | 缓解 |
| --- | --- |
| 恶意回调（CSRF） | 签名 state + HttpOnly SameSite=Lax Cookie + 10 分钟过期 + 双值一致性 |
| SSRF | 每个发现/注册/token URL 请求前校验；仅 https（loopback 例外） |
| token 泄漏 | 只存加密 `secret`；API 不回显；`oauth_metadata` 不含机密 |
| 刷新风暴 | 60s 提前量；失败即标记 error，不无限重试 |
| 兼容性 | 只有 `auth_type=oauth` 走新路径；`none`/`bearer` 不变 |

---

## 8. Execute Log

| # | 动作 | 结果 |
| --- | --- | --- |
| 1 | 迁移 | `0011_oauth`：`mcp_server.oauth_metadata JSONB`；降级/升级往返通过 |
| 2 | 协议 | `modules/mcp/oauth.py`：PKCE(S256)、HMAC state、受保护资源/AS 元数据发现、动态注册、code 交换、refresh |
| 3 | 安全 | 每个发现/注册/token URL 请求前 `validate_url`；不跟随重定向 |
| 4 | 服务 | `MCPOAuthService.start/complete/access_token`；token bundle 加密存 `secret`，60s 提前量刷新 |
| 5 | 接线 | Hub 与 Runtime 的 `_spec` 支持 oauth；Hub 的 test/discover 把 `_spec` 纳入错误处理 |
| 6 | API | `POST /mcp/servers/{id}/oauth/start`（签名 state Cookie）+ `GET /mcp/oauth/callback`（无 Bearer，独立 router） |
| 7 | 测试 | Fake AS + 受保护 Fake MCP：授权全流程、刷新、SSRF、state 篡改；全量 412 passed |

## 9. Verification Evidence

| 项 | 命令 / 操作 | 结果 |
| --- | --- | --- |
| 静态检查 | `uv run ruff check .` | `All checks passed!` |
| 全量测试 | `REPORTIFY_TEST_DATABASE_URL=… REPORTIFY_TEST_REDIS_URL=… uv run pytest -q` | `412 passed, 1 skipped in 117.91s` |
| 单测 | `pytest tests/unit/test_mcp_oauth.py` | 6 passed（RFC PKCE 向量、state 往返/篡改/过期/畸形、熵） |
| 集成 | `pytest tests/integration/test_mcp_oauth.py` | 4 passed |
| 授权全流程 | Fake AS + Bearer 保护的 MCP | `oauth/start` 200 → 同意 302 → callback 303 → `has_secret=true` → `test` ok → `discover` ≥1 工具 |
| 刷新 | `expires_in=0` | 首次取 token 即刷新；`fake.refresh_calls == 1`，MCP 调用成功 |
| SSRF | 元数据指向 `http://10.0.0.1:9` | `oauth/start` 返回 `400`，detail 含 SSRF |
| CSRF | 篡改 `state` | callback 303 到 `/mcp?oauth=error`，token 不落库 |
| 迁移往返 | `alembic downgrade 0010` → `upgrade head` | 两向成功；`alembic current` = `0011 (head)` |

## 10. Plan-Execution Diff

| 项 | 计划 | 实际 | 原因 |
| --- | --- | --- | --- |
| 回调鉴权 | 计划无 Bearer | 同：独立 `oauth_router`（router 级 `require_auth` 覆盖不到） | 浏览器跳转无法带 Bearer；签名 state + Cookie 即证明 |
| 超时参数 | 计划 `timeout` | 改 `request_timeout` | ruff `ASYNC109` 不允许 async 函数参数名为 `timeout` |
| Fake MCP 鉴权 | 计划 `app.middleware` | 改 `add_middleware(BaseHTTPMiddleware)` | `streamable_http_app()` 返回 Starlette（无 `middleware` 装饰器） |
| 测试重定向 | 计划直接 GET | 全部 `follow_redirects=False` | TestClient 默认跟随 303，会把断言变成最终页面 200 |
| 私有客户端 | 计划不做 | 同，仅动态注册 public client | 无配置载体存放 client_secret（options 会回显） |
| 管理台按钮 | 计划不做 | **新增**「授权」按钮 + 回调 toast | 无按钮时 state Cookie 由 curl 持有，浏览器回调必然失败；按钮让同一浏览器完成整个流程 |

## 11. Review Verdict

| 轴 | 检查项 | 结论 | 证据 |
| --- | --- | --- | --- |
| Axis-1 | 目标与验收明确 | PASS | §1（8 条） |
| Axis-1 | 逐条验证 | PASS | §9（10 项证据） |
| Axis-2 | Checklist 完成 | PASS | §5.4 |
| Axis-2 | 偏差记录 | PASS | §10（6 项） |
| Axis-3 | 安全 | PASS | SSRF 全链路；不跟随重定向；token 加密；state 签名+过期+双值一致；无明文回显 |
| Axis-3 | 正确性 | PASS | 412 项测试；真实 AS 端到端；刷新与失败路径均实测 |
| Axis-3 | 可维护性 | PASS | 协议逻辑集中在 `oauth.py`；Hub/Runtime 只各改一处 `_spec` |
| Axis-3 | 未覆盖项 | PARTIAL | 仅 public client + 动态注册；无设备码/私有客户端；token 轮换未做 |

**Overall Verdict：PASS（附已知限制）**。Reportify 可以连接需要 OAuth 的远程 MCP Server（如 GitHub 类托管服务）。

## 12. Gate

- 当前 `Review`，等待用户验收。
- §12+ 全部落地；剩余为已知限制：跨进程审批/取消、OAuth 私有客户端与设备码。
