# Reportify M24 · OAuth `private_key_jwt` — Spec

> 层级：Feature Spec（MCP 授权能力）
> 依据：`AGENTS.md` §6/§8、`docs/architecture/03-tooling-and-mcp.md` §7.4/§11.1、
> `src/reportify/modules/mcp/oauth.py`（M15/M17/M23）、`modules/mcp/hub.py`、`modules/mcp/schemas.py`。
> 前置：M0–M23 已实现。私有 client 目前只支持 `client_secret_post`；使用非对称密钥的授权服务器
> （要求 `private_key_jwt`）无法接入。

---

## 0. 状态

| 字段 | 值 |
| --- | --- |
| Phase | `Review` |
| Status | `IMPLEMENTED`（等待用户验收） |
| Approval | 目标轮次指令（2026-12-06），承接用户「继续」与 2026-12-05「继续按照spec推进，按阶段自动提交pr」 |
| 任务单元 | RS256 client assertion、密钥加密存储、token/refresh/device 三条取 token 路径、Fake AS 验签与测试 |
| 不包含 | EC/EdDSA 密钥、`jwks`/`jwks_uri` 动态注册、密钥轮换 UI、`client_secret_jwt` |

**Done Contract**：配置了 `oauth_client_id` + `oauth_private_key` 的 Server，在授权的三条取 token 路径上
都用 RS256 `client_assertion` 认证；授权服务器验签通过后连接成功，密钥只以加密形式落库。

---

## 1. 目标与验收

1. `MCPServerCreate` / `MCPServerUpdate` 增加 `oauth_private_key`（PEM，SecretStr）：
   - 必须与 `oauth_client_id` 同时出现；
   - 与 `oauth_client_secret` 互斥（同一 client 只能选一种认证方式）；
   - 非 `auth_type=oauth` 时出现 → 422。
2. 密钥加密存 `secret`（name `mcp-oauth-key:<slug>`），`mcp_server.oauth_metadata.token_endpoint_auth_method`
   记录 `private_key_jwt`，动态注册路径仍保持 `none`（本阶段只支持预注册 client）。
3. `MCPOAuthService` 新增 RS256 断言构造：`iss`/`sub` = client_id，`aud` = token endpoint，
   `jti` 随机，`exp` = 现在 +300s；header `{"alg":"RS256","typ":"JWT"}`。
4. 三条路径都使用断言：授权码交换、refresh、设备码轮询。
5. Fake AS 支持 `require_private_key_jwt`：用公钥验签并校验 `iss`/`aud`/`exp`；
   新增 `tests/integration/test_mcp_oauth_private_key.py` 覆盖成功、refresh、设备码、错密钥、字段互斥。
6. `ruff`、全量 pytest 全绿；PR 三个 job 全绿后合并。

---

## 2. In / Out of Scope

**In**：schema 字段与校验、密钥存储、JWT 断言、三条取 token 路径、Fake AS 验签、测试与文档。

**Out**：EC/EdDSA；`jwks_uri` 动态注册（RFC 7591 的 `jwks` 字段）；密钥轮换/双密钥；`client_secret_jwt`；
把私钥下发到浏览器或 API 响应。

---

## 3. Research Findings

| 事实 | 结论 | 影响 |
| --- | --- | --- |
| M17 只支持 `client_secret_post`（`CLIENT_SECRET_NAME` + 表单字段） | 非对称认证缺失 | 增加密钥路径 |
| token 表单在 `_exchange` / `_refresh` / `_poll_device` 三处各自拼装 | 认证方式必须集中 | 抽 `_client_auth()` |
| 设备码轮询可能跨过断言的 300s 有效期 | 断言必须每次轮询重新签名 | 不能在发起时缓存断言 |
| `cryptography` 已是运行依赖（`SecretService` 使用） | RS256 签名无需新依赖 | 直接用它 |
| 动态注册文档当前 `token_endpoint_auth_method: none` | `jwks` 注册超出本阶段 | 只支持预注册 client，schema 强制 client_id |

来源：`src/reportify/modules/mcp/oauth.py`、`pyproject.toml`（cryptography）、RFC 7523 §2.2 / RFC 7519（2026-12-06 查阅）。

---

## 4. Open Questions（默认决策）

| # | 问题 | 决策 |
| --- | --- | --- |
| Q1 | 算法 | 仅 RS256；其它 `alg` 明确不做 |
| Q2 | 密钥来源 | 操作者提供的 PEM（PKCS#8 / PKCS#1），与 M17 client_secret 同一入口 |
| Q3 | 认证方式选择 | 由「是否提供私钥」决定，字段互斥，避免歧义 |
| Q4 | 断言有效期 | 300s；每次 token 请求重新签名 |
| Q5 | 存储 | `secret` 表加密，name `mcp-oauth-key:<slug>` |
| Q6 | 响应暴露 | 只回 `has_secret`，不回密钥内容 |

---

## 5. Plan（Contract）

### 5.1 File Changes

| 路径 | 动作 | 内容 |
| --- | --- | --- |
| `src/reportify/modules/mcp/schemas.py` | 更新 | `oauth_private_key` 字段与三条校验 |
| `src/reportify/modules/mcp/oauth.py` | 更新 | `CLIENT_KEY_NAME`、`client_assertion()`、`_client_auth()`；三条路径改用断言 |
| `src/reportify/modules/mcp/hub.py` | 更新 | 创建/更新时加密存密钥并写 `token_endpoint_auth_method` |
| `tests/integration/fake_oauth.py` | 更新 | `require_private_key_jwt` + 公钥验签 |
| `tests/integration/test_mcp_oauth_private_key.py` | 新增 | 5 类用例 |
| `docs/architecture/03-tooling-and-mcp.md` | 更新 | §7.4/§11.1 |
| `docs/architecture/09-engineering.md`、`docs/architecture/README.md`、README、AGENTS/CLAUDE | 更新 | 进度与状态 |
| `mydocs/specs/2026-12-06_11-15_Reportify-M24-Private-Key-JWT.md` | 新增 | 本文件 |

### 5.2 关键片段

```python
def client_assertion(private_key_pem: str, *, client_id: str, audience: str) -> str:
    header = {"alg": "RS256", "typ": "JWT"}
    claims = {
        "iss": client_id,
        "sub": client_id,
        "aud": audience,
        "iat": int(time.time()),
        "exp": int(time.time()) + 300,
        "jti": uuid4().hex,
    }
    signing_input = f"{_b64(header)}.{_b64(claims)}".encode("ascii")
    key = load_pem_private_key(private_key_pem.encode("utf-8"), password=None)
    signature = key.sign(signing_input, padding.PKCS1v15(), hashes.SHA256())
    return f"{signing_input.decode('ascii')}.{_b64_url(signature)}"
```

### 5.3 行为细节

- `_client_auth(session, server, client_id, token_endpoint)`：读取 metadata；`private_key_jwt` → 断言参数；
  有 client_secret → `client_secret`；都没有 → 空。
- 设备码会话保存「私钥或 client_secret」的明文（仅进程内），每次轮询重建认证参数。
- 私钥解析失败 → `OAuthError("oauth private key is not a valid PEM RSA key")`，不落日志全文。
- Hub 只在提供私钥时写 `token_endpoint_auth_method`；清除字段暂不支持（后续可加）。
- Fake AS 用 `cryptography` 验签，失败返回 `invalid_client`。

### 5.4 Checklist

- [ ] 1. schema 与校验。
- [ ] 2. 断言与三条路径。
- [ ] 3. Hub 存储。
- [ ] 4. Fake AS 与测试。
- [ ] 5. 文档与状态。
- [ ] 6. 本机与 CI 验证。
- [ ] 7. PR 合并。

---

## 6. 验证方式

| 项 | 命令 / 操作 | 期望 |
| --- | --- | --- |
| 授权码 + 断言 | `pytest tests/integration/test_mcp_oauth_private_key.py -q` | 连接成功且 AS 验签通过 |
| refresh | 同上 | 第二次 token 调用仍带断言 |
| 设备码 + 断言 | 同上 | 轮询携带断言并成功 |
| 错密钥 | 同上 | `invalid_client` → 400 |
| 字段互斥 | 同上 | 422 |
| 全量 | `uv run pytest -q` | 全绿 |
| 静态 | `ruff check` / `format --check` | 通过 |

---

## 7. 风险与回滚

| 风险 | 缓解 |
| --- | --- |
| 私钥泄漏到日志/响应 | 只存 `secret`；错误信息不回显 PEM；API 只回 `has_secret` |
| 断言被重放 | `jti` 随机 + 300s `exp`；AS 侧校验由对端负责 |
| 密钥格式不兼容 | 解析失败给出明确错误；文档注明 RS256/PEM |
| 回滚 | 删除字段与断言分支，M17 的 client_secret 路径不变 |

---

## 8. Execute Log

| # | 动作 | 结果 |
| --- | --- | --- |
| 1 | 字段与校验 | `oauth_private_key` 加入 create/update；缺 client_id、与 secret 并存、非 oauth 均 422 |
| 2 | 断言 | `client_assertion()` 用 `cryptography` 做 RS256（PKCS#1 v1.5 + SHA-256），`jti` 随机、`exp` 300s |
| 3 | 认证集中 | `_client_auth()` / `_auth_fields()` 统一产出 `client_assertion*` 或 `client_secret`；授权码、refresh、设备码共用 |
| 4 | 存储 | Hub 加密存密钥（`mcp-oauth-key:<slug>`），metadata 写 `token_endpoint_auth_method=private_key_jwt` |
| 5 | Fake AS | `require_private_key_jwt` + 公钥验签（alg/iss/sub/aud/exp），`assertion_calls` 计数 |
| 6 | 测试 | `test_mcp_oauth_private_key.py` 5 条：连接、refresh、设备码、字段互斥、错密钥 |
| 7 | 文档 | 03 §7.4/§11.1、09 §12、`docs/architecture/README.md`、README、AGENTS/CLAUDE |
| 8 | 验证 | 相关 18 passed；全量 450 passed + 1 skipped；ruff/format 通过 |
| 9 | PR | 分支 `feat/m24-private-key-jwt` → PR #6 → 三个 job → squash 合并 |

## 9. Verification Evidence

| 项 | 命令 / 操作 | 结果 |
| --- | --- | --- |
| 新增用例 | `pytest tests/integration/test_mcp_oauth_private_key.py -q` | 5 passed |
| OAuth 回归 | `pytest test_mcp_oauth.py test_mcp_oauth_device.py test_mcp_oauth_private_key.py -q` | `18 passed in 37.33s` |
| 断言次数 | Fake AS `assertion_calls` | 授权码 ≥1；refresh 后递增；设备码轮询 ≥1 |
| 错密钥 | `_authorize(..., expect_connected=False)` | 回调 303 到 `oauth=error`，`has_secret=false` |
| 静态检查 | `uv run ruff check .` | `All checks passed!` |
| 格式 | `uv run ruff format --check .` | 全仓通过 |
| 全量（本机） | `pytest -q`（真实 PG/Redis） | `450 passed, 1 skipped in 217.31s` |
| CI | run `47602141833`（PR #6） | `lint` / `image` success；`test` `451 passed, 2 warnings in 108.87s` |

## 10. Plan-Execution Diff

| 项 | 计划 | 实际 | 原因 |
| --- | --- | --- | --- |
| Secret 写入辅助 | 计划复用 `_upsert_client_secret` | 泛化为 `_upsert_secret(name, value)` | 密钥与 client_secret 共用逻辑 |
| 设备码会话 | 计划只存 client_secret | 增加 `auth_method` 与 `private_key` | 轮询每次要重新签名断言 |
| 算法限制 | 计划 RS256 | 显式拒绝非 RSA 私钥 | EC 需要不同 padding，本阶段不做 |
| 测试条数 | 计划 5 类 | 5 条 | 与计划一致 |

## 11. Review Verdict

| 轴 | 检查项 | 结论 | 证据 |
| --- | --- | --- | --- |
| Axis-1 | 目标与验收 | PASS | §1（6 条） |
| Axis-1 | 逐条验证 | PASS | §9（8 项） |
| Axis-2 | Checklist | PASS | §5.4 |
| Axis-2 | 偏差 | PASS | §10（4 项） |
| Axis-3 | 安全 | PASS | 私钥只存 `secret`；API 只回 `has_secret`；断言含 `jti`/`exp`；错误信息不含 PEM |
| Axis-3 | 正确性 | PASS | 三条取 token 路径都在真实 AS 验签下通过 |
| Axis-3 | 可维护性 | PASS | 认证方式集中在 `_auth_fields`，新增路径不会漏 |
| Axis-3 | 未覆盖项 | PARTIAL | EC/EdDSA、`jwks` 动态注册、密钥轮换 |

**Overall Verdict：PASS**。私有 client 从「只能共享密钥」补齐到「非对称断言」，且三条 token 路径行为一致。

## 12. Gate

- 当前 `Review`，等待用户验收；PR #6 三个检查通过后 squash 合并。
- 下一阶段候选：报告回滚/对比、跨机器压测。
