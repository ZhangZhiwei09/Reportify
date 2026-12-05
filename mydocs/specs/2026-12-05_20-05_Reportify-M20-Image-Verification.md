# Reportify M20 · 镜像构建与容器冒烟 — Spec

> 层级：Chore Spec（交付流水线第二阶段）
> 依据：`AGENTS.md` §8、`docs/architecture/09-engineering.md` §9/§12、`Dockerfile`、`docker-compose.yml`、M19 Spec。
> 前置：M0–M19 已实现；CI 已有 `lint` + `test`，但从未在 CI 里构建过镜像，部署链路（镜像 → 迁移 → api）没有自动证据。

---

## 0. 状态

| 字段 | 值 |
| --- | --- |
| Phase | `Review` |
| Status | `IMPLEMENTED`（等待用户验收） |
| Approval | 用户指令「继续按照spec推进，按阶段自动提交pr」（2026-12-05） |
| 任务单元 | Compose 共享镜像 tag、CI `image` job（构建 + 起栈 + `/ready` 冒烟）、契约测试与文档 |
| 不包含 | 多 worker 压测（M21）、镜像签名/SBOM、K8s、推送镜像仓库 |

**Done Contract**：`docker compose build` 只产出一个镜像并被 migrate/api/worker 共用；
CI 的 `image` job 能从零构建镜像、起 Compose 栈、等待 `/api/v1/ready` 返回 `ready` 后干净退出；
本机同样跑通一次，并留下证据。

---

## 1. 目标与验收

1. `docker-compose.yml` 的 `migrate` / `api` / `worker` 统一引用 `image: ${REPORTIFY_IMAGE:-reportify:local}`，
   同一镜像只构建一次、三服务共用。
2. `.github/workflows/ci.yml` 新增 `image` job：
   - `docker compose build` → `docker compose up -d postgres redis migrate api`；
   - 轮询 `GET /api/v1/ready` 直到 `"status":"ready"`（最多约 120s）；
   - 失败时输出 `docker compose logs`；`if: always()` 执行 `docker compose down -v`。
3. 契约测试扩展：
   - `tests/unit/test_ci_workflow.py` 覆盖 `image` job 的构建/起栈/就绪/清理命令；
   - `tests/unit/test_delivery.py` 断言三个服务共享同一镜像引用。
4. 修复部署验证发现的启动缺陷：Compose 把 `REPORTIFY_DEEPSEEK_API_KEY` / `REPORTIFY_AUTH_TOKEN` /
   `REPORTIFY_NOTIFY_WEBHOOK_URL` 展开为空字符串时，应视为「未配置」，使 api 能在无模型密钥时启动，
   并由运行时返回 `model_not_configured`。
5. 文档同步：09 §5/§8.1/§9/§12、README、AGENTS/CLAUDE 状态到 M0–M20。
6. 本机验证：`docker compose -p reportify-smoke build` + 起栈 + `/ready` 为 `ready` + 清理；
   `ruff` 与全量 pytest 全绿（含新增契约与配置用例）。
7. PR 上 `lint` / `test` / `image` 三个 job 全绿后合并。

---

## 2. In / Out of Scope

**In**：Compose 镜像引用、CI `image` job、契约测试、文档与规则文件状态。

**Out**：多 worker 并发压测（M21）；镜像推送/签名/SBOM/漏洞扫描；K8s manifests；构建缓存优化
（GHA cache 可作为后续项）；Windows 容器镜像；生产 TLS/反向代理。

---

## 3. Research Findings

| 事实 | 结论 | 影响 |
| --- | --- | --- |
| 本机 `docker build -t reportify:m20-local .` 成功：`reportify:m20-local 96d8e4e16020 1.23GB`，容器内 `import reportify` 输出 `0.1.0 3.12.16` | 多阶段构建可用，运行镜像自洽 | 本地可复现构建 |
| Compose 三个服务只有 `build: .`、没有 `image:` | Compose 按服务名分别打 tag（`reportify-api` / `reportify-worker` / `reportify-migrate`），语义上是三份镜像 | 需要共享 `image:` |
| `postgres` / `redis` 服务不映射宿主机端口 | 本地起栈不会与 `127.0.0.1:55432` 的测试库、`6379` 的临时 Redis 冲突 | 本地可直接起栈 |
| `api` 映射 `127.0.0.1:8000`，`REPORTIFY_QUEUE_ENABLED=true` | `/ready` 会同时检查 PostgreSQL 与 Redis | 冒烟用 `/ready` 而不是 `/health` |
| `migrate` 是一次性服务，`api` 依赖 `service_completed_successfully` | `up -d ... migrate api` 会先迁移再起 api | 冒烟覆盖真实部署顺序 |
| 首次冒烟失败：`pydantic_ai.exceptions.UserError: Set the DEEPSEEK_API_KEY ...`，api 退出 | Compose 的 `${REPORTIFY_DEEPSEEK_API_KEY:-}` 展开为空字符串，`Settings` 把它当成已配置的密钥 | 需要把空白密钥归一化为未配置 |
| GitHub 托管 runner 自带 Docker Engine | 不需要 DinD | `image` job 可直接用 `docker compose` |

来源：本机 Docker Desktop 29.4.0 实测（2026-12-05 19:53）、`docker-compose.yml`、`Dockerfile`。

---

## 4. Open Questions（默认决策）

| # | 问题 | 决策 |
| --- | --- | --- |
| Q1 | 镜像命名 | `reportify:local`，可用 `REPORTIFY_IMAGE` 覆盖 |
| Q2 | CI 冒烟用 compose 还是 `docker run` | 用 compose：同时验证迁移顺序与依赖条件 |
| Q3 | 就绪判据 | `/api/v1/ready` 返回 `"status":"ready"`（含 DB 与 Redis 检查） |
| Q4 | 是否启动 worker | 不启动；worker 的多并发验证属于 M21 |
| Q5 | 构建缓存 | 本阶段不加 GHA cache，保持工作流可读；作为后续优化项 |
| Q6 | 失败诊断 | 轮询超时与 job 失败时都打印 `docker compose logs --no-color` |

---

## 5. Plan（Contract）

### 5.1 File Changes

| 路径 | 动作 | 内容 |
| --- | --- | --- |
| `docker-compose.yml` | 更新 | migrate/api/worker 增加共享 `image` |
| `src/reportify/core/config.py` | 更新 | 空白 `auth_token` / `deepseek_api_key` / `notify_webhook_url` 归一化为 `None` |
| `tests/unit/test_config.py` | 更新 | 空白密钥与有效密钥两组用例 |
| `.github/workflows/ci.yml` | 更新 | 新增 `image` job（build → up → ready → logs/down） |
| `tests/unit/test_ci_workflow.py` | 更新 | `image` job 契约；jobs 集合变为三个 |
| `tests/unit/test_delivery.py` | 更新 | 三服务共享镜像引用 |
| `docs/architecture/09-engineering.md` | 更新 | §8.1、§9、§12 |
| `README.md` | 更新 | 部署验证命令 |
| `AGENTS.md`、`CLAUDE.md` | 更新 | 状态到 M0–M20 |
| `mydocs/specs/2026-12-05_20-05_Reportify-M20-Image-Verification.md` | 新增 | 本文件 |

### 5.2 关键片段

```yaml
# docker-compose.yml（三个服务相同）
    image: ${REPORTIFY_IMAGE:-reportify:local}
    build: .
```

```yaml
  image:
    name: image (compose smoke)
    runs-on: ubuntu-24.04
    timeout-minutes: 25
    steps:
      - uses: actions/checkout@v7.0.1
      - run: docker compose build
      - run: docker compose up -d postgres redis migrate api
      - run: |
          for attempt in $(seq 1 60); do
            if curl -fsS http://127.0.0.1:8000/api/v1/ready | grep -q '"status":"ready"'; then
              exit 0
            fi
            sleep 2
          done
          docker compose logs --no-color
          exit 1
      - if: always()
        run: docker compose down -v --remove-orphans
```

### 5.3 行为细节

- 共享 `image` 后，`docker compose build` 只产生一个 tag；`migrate` / `api` / `worker` 使用同一层，
  避免三份等价镜像占用磁盘与推送通道。
- 空白密钥归一化发生在字段校验前（`mode="before"`）：`""` 与纯空白都变成 `None`；
  `model_configured` 随之为 `False`，`/config` 如实返回，运行请求由 Runtime 返回 `model_not_configured`。
- 就绪轮询上限 60 次 × 2s ≈ 120s：覆盖 `postgres`/`redis` 健康检查 + 迁移 + uvicorn 启动。
- `image` job 与 `lint`/`test` 并行；它不依赖 Python 环境，不需要 `setup-uv`。
- 本机用独立项目名 `reportify-smoke` 起栈，不触碰 `reportify-postgres-1` 与临时 Redis。

### 5.4 Checklist

- [ ] 1. Compose 共享镜像。
- [ ] 2. CI `image` job。
- [ ] 3. 契约测试更新。
- [ ] 4. 文档与状态。
- [ ] 5. 本机与 CI 验证。
- [ ] 6. PR 合并。

---

## 6. 验证方式

| 项 | 命令 / 操作 | 期望 |
| --- | --- | --- |
| Compose 解析 | `docker compose config` | 三个服务 `image` 均为 `reportify:local` |
| 本机构建 | `docker compose -p reportify-smoke build` | 成功，单镜像 |
| 本机冒烟 | `docker compose -p reportify-smoke up -d postgres redis migrate api` + `curl /api/v1/ready` | `{"status":"ready","database":true,"redis":true}` |
| 清理 | `docker compose -p reportify-smoke down -v --remove-orphans` | 无残留 |
| 契约测试 | `uv run pytest tests/unit/test_ci_workflow.py tests/unit/test_delivery.py -q` | 全过 |
| 全量 | `uv run pytest -q` | 全绿 |
| CI | PR 的 `lint` / `test` / `image` | 三个 success |

---

## 7. 风险与回滚

| 风险 | 缓解 |
| --- | --- |
| `image` job 拉长 PR 时间（约 +3–4 分钟） | 独立 job 并行；构建缓存留作后续优化 |
| 端口 8000 被占用 | runner 上独占；本机验证前确认空闲 |
| 冒烟失败但日志缺失 | 轮询超时与 `if: always()` 都会打印 compose logs |
| 共享镜像影响本地开发 | 仍保留 `build: .`，`docker compose build` 行为不变 |
| 回滚 | 移除 compose 的 `image:` 与 `image` job，其余文件无耦合 |

---

## 8. Execute Log

| # | 动作 | 结果 |
| --- | --- | --- |
| 1 | 共享镜像 | `migrate` / `api` / `worker` 统一 `image: ${REPORTIFY_IMAGE:-reportify:local}` + `build: .` |
| 2 | CI | 新增 `image` job：`docker compose build` → `up -d` → `/api/v1/ready` 轮询 → 失败打印 logs → `if: always()` 清理 |
| 3 | 部署缺陷 | 首次本机冒烟时 api 因 `DEEPSEEK_API_KEY` 为空退出；`Settings` 增加空白归一化（`auth_token` / `deepseek_api_key` / `notify_webhook_url`） |
| 4 | 契约 | `test_ci_workflow.py` 增至 12 条；`test_delivery.py` 增加共享镜像断言；`test_config.py` 增加空白/有效密钥两组用例 |
| 5 | 文档 | 09 §5/§8.1/§9/§12、`docs/architecture/README.md`、README、AGENTS/CLAUDE |
| 6 | 本机验证 | `docker compose -p reportify-smoke build` → 起栈 → `/ready` 200 → `down -v`；全量 pytest 437 passed + 1 skipped |
| 7 | PR | 分支 `feat/m20-image` → PR #2 → 三个 job → squash 合并 |

## 9. Verification Evidence

| 项 | 命令 / 操作 | 结果 |
| --- | --- | --- |
| Compose 解析 | `docker compose config` | `api` / `migrate` / `worker` 均为 `image: reportify:local` |
| 本机构建 | `docker compose -p reportify-smoke build` | 成功，单一 tag `reportify:local` |
| 冒烟（修复前） | `docker compose up -d … api` | api 启动失败：`UserError: Set the DEEPSEEK_API_KEY …` |
| 冒烟（修复后） | `curl http://127.0.0.1:8000/api/v1/ready` | `200 {"status":"ready","database":true,"redis":true}` |
| 容器身份 | `docker compose exec api id` | `uid=10001(appuser)` |
| 能力端点 | `curl /api/v1/config` | `model.configured=false`、`auth_required=false`、`version=0.1.0` |
| 清理 | `docker compose -p reportify-smoke down -v` | 网络、卷均删除 |
| 契约/配置测试 | `pytest tests/unit/test_ci_workflow.py tests/unit/test_delivery.py tests/unit/test_config.py` | `33 passed` |
| 全量（本机） | `pytest -q`（真实 PG/Redis） | `437 passed, 1 skipped in 135.59s` |
| CI | run `47517653111`（PR #2） | `lint` success；`test` `438 passed in 73.76s`；`image` ready after 3 attempts |

## 10. Plan-Execution Diff

| 项 | 计划 | 实际 | 原因 |
| --- | --- | --- | --- |
| 改动范围 | 只做 compose + CI | 追加配置修复 | 部署冒烟暴露「空字符串密钥被当成已配置」的真实缺陷 |
| 契约测试条数 | 计划 12 条（含 1 条 image） | 12 条 + 交付/配置 4 条 | 分别落在对应测试文件 |
| 本机起栈 | 计划独立项目名 | 一致（`reportify-smoke`） | 不干扰 `reportify-postgres-1` 与临时 Redis |
| 镜像体积 | 未设目标 | 1.23GB | 含 pandas/numpy 等科学计算依赖，可接受 |

## 11. Review Verdict

| 轴 | 检查项 | 结论 | 证据 |
| --- | --- | --- | --- |
| Axis-1 | 目标与验收 | PASS | §1（7 条） |
| Axis-1 | 逐条验证 | PASS | §9（10 项） |
| Axis-2 | Checklist | PASS | §5.4 |
| Axis-2 | 偏差 | PASS | §10（4 项，含计划外配置修复） |
| Axis-3 | 安全 | PASS | 容器 uid 10001；镜像无 secrets；空白密钥不再被误判为已配置 |
| Axis-3 | 正确性 | PASS | 本机冒烟 `/ready` 通过；CI `image` job 覆盖同一路径 |
| Axis-3 | 可维护性 | PASS | 共享 tag 由契约测试锁定；冒烟失败自带日志 |
| Axis-3 | 未覆盖项 | PARTIAL | 多 worker 并发（M21）；构建缓存优化 |

**Overall Verdict：PASS**。镜像从「从未构建过」变为「CI 每次构建 + 起栈 + 就绪探针」，
并顺带修掉一处会导致 `docker compose up` 直接失败的开箱缺陷。

## 12. Gate

- 当前 `Review`，等待用户验收；PR #2 三个检查通过后 squash 合并。
- 下一阶段：M21 多 worker 并发压测（真实 arq consumer）。
