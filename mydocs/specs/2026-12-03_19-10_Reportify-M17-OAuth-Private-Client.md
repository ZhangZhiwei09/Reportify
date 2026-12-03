# Reportify M17 · OAuth Private Client — Spec

> 层级：Feature Spec（补齐 M15 的已知限制）
> 依据：`03-tooling-and-mcp.md` §7.4/§11、M15 Spec §12。
> 前置：M0–M16 已实现（418 项测试通过）。M15 只支持动态注册的 public client；不提供注册端点的授权服务器无法接入。

---

## 0. 状态

| 字段 | 值 |
| --- | --- |
| Phase | `Review` |
| Status | `IMPLEMENTED`（等待用户验收） |
| Approval | 用户指令「补上」（2026-12-03） |
| 任务单元 | 预注册 client_id / client_secret 的配置、存储（加密）、跳过注册、token 请求携带 secret |
| 不包含 | `private_key_jwt`、mTLS、设备码、按用户区分 client |

**Done Contract**：创建 OAuth Server 时可提供 `oauth_client_id` 与 `oauth_client_secret`；
start 跳过动态注册；授权码与刷新请求携带 `client_secret`（client_secret_post）；
未提供 client_id 且授权服务器无注册端点时给出明确 400。

---

## 1. 目标与验收

1. `POST/PATCH /api/v1/mcp/servers` 接受 `oauth_client_id`（≤200）与 `oauth_client_secret`（SecretStr）。
2. 校验：非 oauth 类型不得带这两个字段；只有 secret 没有 client_id → 422；oauth 不得同时带静态 token。
3. `oauth_client_id` 存 `mcp_server.oauth_metadata.client_id`；`oauth_client_secret` 加密存 `secret`，名字 `mcp-oauth-client:<slug>`。
4. `oauth/start`：已配置 client_id 时跳过动态注册（即使授权服务器提供注册端点），并缓存 `redirect_uri` 与发现端点。
5. 授权码交换与 refresh 在存在 client_secret 时以表单字段 `client_secret` 发送。
6. 无 client_id 且 `registration_endpoint` 缺失 → `400`，detail 指明不支持动态注册。
7. 既有 public client（动态注册）行为不变；`ruff`、`pytest` 全绿（含既有 418 项）。

---

## 2. In / Out of Scope

**In**：schema 字段与校验、Hub 持久化、`MCPOAuthService` 读取与请求参数、Fake AS 支持明文 client、测试、文档。

**Out**：`client_secret_basic` 之外的认证方式、client 轮换 UI、按用户 client。

---

## 3. Research Findings

| 事实 | 结论 | 影响 |
| --- | --- | --- |
| `oauth_metadata` 已用于缓存端点与 client_id | client_id 可直接复用 | 无迁移 |
| `secret` 表按唯一 name 存储，`secret_id` 列已用于 token | client secret 用独立 name 行 | 不动 schema |
| M15 的 `_ensure_client` 优先用 metadata.client_id | 加「已配置即跳过注册」分支即可 | 改动小 |
| token 端点通常接受 `client_secret_post` | 表单字段即可 | 不引入 Basic |

## 4. Open Questions（默认决策）

| # | 问题 | 决策 |
| --- | --- | --- |
| Q1 | client secret 存放 | 独立 `secret` 行（name 约定），与 token bundle 分离 |
| Q2 | 认证方式 | `client_secret_post`；`private_key_jwt`/Basic 不做 |
| Q3 | 注册端点存在时 | 配置了 client_id 仍跳过注册（用户选择优先） |
| Q4 | 更新语义 | PATCH 提供 client_id/secret 即覆盖；secret 只写不回显 |
| Q5 | 删除 server | client secret 行随 server 删除手工清理？保留（无 FK），与 token secret 一致 |

---

## 5. Plan（Contract）

### 5.1 File Changes

| 路径 | 动作 | 内容 |
| --- | --- | --- |
| `src/reportify/modules/mcp/schemas.py` | 更新 | `oauth_client_id/secret` 与校验 |
| `src/reportify/modules/mcp/hub.py` | 更新 | create/update 持久化 client 字段 |
| `src/reportify/modules/mcp/oauth.py` | 更新 | `CLIENT_SECRET_NAME`、`_client_secret`、跳过注册、token 携带 secret |
| `tests/integration/fake_oauth.py` | 更新 | 机密 client + 关闭注册 |
| `tests/integration/test_mcp_oauth.py` | 更新 | 私有 client 端到端与拒绝路径 |

### 5.2 关键签名

```python
async def MCPOAuthService._client_secret(session, server) -> str | None: ...
def CLIENT_SECRET_NAME -> "mcp-oauth-client:{slug}"
```

### 5.3 行为细节

- create：`oauth_client_id` → `oauth_metadata.client_id`；`oauth_client_secret` → 加密 secret 行；两者都可选。
- update：提供 client_id 合并 metadata；提供 secret 时要求 client_id 存在（原有或本次）。
- `_ensure_client`：metadata 有 client_id 时返回它并补写 `redirect_uri`/端点；否则走 M15 动态注册。
- `_exchange` / `_refresh`：`client_secret` 存在时加入表单 `client_secret`。

### 5.4 Checklist

- [x] 1. schema 与校验。
- [x] 2. Hub 持久化。
- [x] 3. 授权/刷新携带 secret。
- [x] 4. Fake AS 与测试。

---

## 6. 验证方式

| 项 | 命令 / 操作 | 期望 |
| --- | --- | --- |
| 静态检查 | `uv run ruff check .` | 通过 |
| 集成 | `pytest tests/integration/test_mcp_oauth.py` | 私有 client 授权成功；无注册端点且无 client_id → 400 |
| 全量 | `uv run pytest -q` | 全绿 |

---

## 7. 风险与回滚

| 风险 | 缓解 |
| --- | --- |
| client secret 泄漏 | 只存加密 `secret`；API 不回显；`oauth_metadata` 不含 secret |
| 配置错 client_id | 授权服务器在 `/authorize` 拒绝 → 400/回调错误页 |
| 私有 client 与注册并存 | 配置优先；文档说明 |
| 移除客户端 | PATCH 覆盖；清空需删除 server |

---

## 8. Execute Log

| # | 动作 | 结果 |
| --- | --- | --- |
| 1 | Schema | `oauth_client_id` / `oauth_client_secret` + 三条校验 |
| 2 | 持久化 | create/update 写 metadata 与加密 secret 行 |
| 3 | 协议 | 跳过注册；授权码/refresh 携带 `client_secret` |
| 4 | Fake AS | 支持机密 client 与 `allow_registration=False` |
| 5 | 测试 | 3 个新集成场景；全量 418 passed |

## 9. Verification Evidence

| 项 | 命令 / 操作 | 结果 |
| --- | --- | --- |
| 静态检查 | `uv run ruff check .` | `All checks passed!` |
| 全量测试 | `REPORTIFY_TEST_DATABASE_URL=… REPORTIFY_TEST_REDIS_URL=… uv run pytest -q` | `418 passed, 1 skipped` |
| 私有 client | 关闭注册 + client_secret | `oauth/start` 成功；授权、测试连接通过；`has_secret=true` |
| 无 client_id | 关闭注册、不配置 client | `oauth/start` → 400，detail 含 registration |
| 校验 | 只有 secret 没有 client_id | `POST` → 422 |

## 10. Plan-Execution Diff

| 项 | 计划 | 实际 | 原因 |
| --- | --- | --- | --- |
| 更新校验 | 计划在 schema 校验 | 放到 Hub（需读现有 auth_type/client_id） | PATCH 字段可缺省，schema 无法判断合并后的状态 |
| secret 存放 | 计划独立 secret 行 | 同（name 约定） | 无需迁移，且与 token bundle 分离 |

## 11. Review Verdict

| 轴 | 检查项 | 结论 | 证据 |
| --- | --- | --- | --- |
| Axis-1 | 目标与验收明确 | PASS | §1（7 条） |
| Axis-1 | 逐条验证 | PASS | §9（5 项证据） |
| Axis-2 | Checklist 完成 | PASS | §5.4 |
| Axis-2 | 偏差记录 | PASS | §10（2 项） |
| Axis-3 | 安全 | PASS | secret 加密、不回显；认证方式固定 |
| Axis-3 | 正确性 | PASS | 418 项测试；Fake AS 机密 client 端到端 |
| Axis-3 | 未覆盖项 | PARTIAL | 无 private_key_jwt/Basic；client 轮换无 UI |

**Overall Verdict：PASS（附后续项）**。OAuth 接入不再限定 public client。

## 12. Gate

- 当前 `Review`，等待用户验收。
