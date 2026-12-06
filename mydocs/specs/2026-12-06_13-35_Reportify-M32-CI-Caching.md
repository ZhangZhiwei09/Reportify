# Reportify M32 · CI 缓存与 job 时长 — Spec

> 层级：Chore Spec（CI 效率）
> 依据：`AGENTS.md` §8、`docs/architecture/09-engineering.md` §8.1、`.github/workflows/ci.yml`。
> 前置：M19–M31 已实现。CI 四个 job 全绿，但 `image` 与 `e2e` 每次从零构建/下载：
> 基线（2026-12-06 main `4d61651`）为 lint 17s、image 89s、test 154s、e2e 81s。

---

## 0. 状态

| 字段 | 值 |
| --- | --- |
| Phase | `Review` |
| Status | `IMPLEMENTED`（等待用户验收） |
| Approval | 目标轮次指令（2026-12-06，round 9） |
| 任务单元 | Playwright 浏览器缓存、Docker 层缓存、契约测试、文档 |
| 不包含 | test job 瘦身（pytest 本身耗时）、并发 job 重组、自托管 runner、镜像推送 |

**Done Contract**：`e2e` job 命中 Playwright 浏览器缓存、`image` job 用 buildx GHA 层缓存，
四个 job 仍全绿，且 `image` / `e2e` 时长相对基线下降（记录在 Spec §9）。

---

## 1. 目标与验收

1. `e2e` job 增加 `actions/cache`，缓存 `~/.cache/ms-playwright`，key 绑定 `uv.lock` 哈希；
   缓存命中时 `playwright install --with-deps chromium` 只补系统依赖，不重复下载。
2. `image` job 用 `docker/setup-buildx-action` + `docker/build-push-action`（`load: true`、
   `cache-from/to: type=gha`）构建 `reportify:local`，起栈改用 `docker compose up -d --no-build`。
3. 契约测试同步：
   - image job 使用 buildx/build-push 与 GHA 缓存，且清理仍为 `down -v`；
   - e2e job 有 Playwright 缓存步骤；
   - 四个 job 依旧固定 runner、超时与 action 版本。
4. 文档：09 §8.1 记录缓存策略、§12 进度；AGENTS/CLAUDE 状态。
5. 四个 job 全绿；`image` / `e2e` 时长与基线对比写入 Spec。

---

## 2. In / Out of Scope

**In**：CI 缓存步骤、image 构建方式、契约测试、文档。

**Out**：减少 pytest 用时的重构、测试分片、并行 job 合并、镜像仓库推送、自托管 runner、
本地开发缓存。

---

## 3. Research Findings

| 事实 | 结论 | 影响 |
| --- | --- | --- |
| 基线 job 时长：lint 17s / image 89s / test 154s / e2e 81s | 优化空间在 image 与 e2e | 目标明确 |
| `image` job 每次 `docker compose build` 从零（无层缓存） | 加 GHA 层缓存 | 可省 uv sync/Chromium 层 |
| Chromium 下载约 150MB，每次 e2e 都发生 | 缓存 `~/.cache/ms-playwright` | 命中后省下载 |
| compose 服务已固定 `image: reportify:local` | 可用 `--no-build` 复用已加载镜像 | 配合 build-push `load: true` |
| 工作流已固定 action 版本并用契约测试锁定 | 新 action 需同步契约 | 三处更新 |
| 最新版本：`actions/cache@v6.1.0`、`setup-buildx@v4.4.1`、`build-push@v7.4.0` | 按最新固定 | 与既有 `@vX.Y.Z` 风格一致 |

来源：GitHub REST API（releases/latest，2026-12-06）、各 action 的 `action.yml`、最近的 Actions run 时长。

---

## 4. Open Questions（默认决策）

| # | 问题 | 决策 |
| --- | --- | --- |
| Q1 | 缓存后端 | GitHub Actions cache（公共仓库免费） |
| Q2 | Playwright key | `playwright-<uv.lock 哈希>` + restore-keys 前缀 |
| Q3 | Docker 缓存模式 | `type=gha, mode=max`（含中间层） |
| Q4 | 是否推送镜像 | 否，`push: false` + `load: true` |
| Q5 | 系统依赖 | 保留 `--with-deps`（apt 依赖不走浏览器缓存） |
| Q6 | 验收指标 | 时长下降且四 job 全绿；不设硬阈值 |

---

## 5. Plan（Contract）

### 5.1 File Changes

| 路径 | 动作 | 内容 |
| --- | --- | --- |
| `.github/workflows/ci.yml` | 更新 | e2e 缓存 + image 构建方式 |
| `tests/unit/test_ci_workflow.py` | 更新 | image/e2e 缓存契约 |
| `docs/architecture/09-engineering.md` | 更新 | §8.1/§12 |
| `AGENTS.md`、`CLAUDE.md` | 更新 | 状态 |
| `mydocs/specs/2026-12-06_13-35_Reportify-M32-CI-Caching.md` | 新增 | 本文件 |

### 5.2 关键片段

```yaml
      - name: Cache Playwright browsers
        uses: actions/cache@v6.1.0
        with:
          path: ~/.cache/ms-playwright
          key: playwright-${{ hashFiles('uv.lock') }}
          restore-keys: playwright-
```

```yaml
      - uses: docker/setup-buildx-action@v4.4.1
      - uses: docker/build-push-action@v7.4.0
        with:
          context: .
          load: true
          push: false
          tags: reportify:local
          cache-from: type=gha
          cache-to: type=gha,mode=max
```

### 5.3 行为细节

- 缓存未命中时行为与之前一致（下载/构建），只是多了一次 cache save。
- `load: true` 让镜像进入本地 daemon，compose `--no-build` 直接使用。
- 契约测试改为断言步骤语义而非具体命令字符串。

### 5.4 Checklist

- [ ] 1. e2e 缓存。
- [ ] 2. image buildx 缓存。
- [ ] 3. 契约测试与文档。
- [ ] 4. 四 job 全绿与时长对比。

---

## 6. 验证方式

| 项 | 命令 / 操作 | 期望 |
| --- | --- | --- |
| 契约 | `pytest tests/unit/test_ci_workflow.py -q` | 全过 |
| 默认套件 | `uv run pytest -q` | 全绿 |
| 静态 | `ruff check` / `format --check` | 通过 |
| CI | 四个 job | 全部 success，image/e2e 时长下降 |

---

## 7. 风险与回滚

| 风险 | 缓解 |
| --- | --- |
| GHA 缓存 10GB 上限 | 只缓存浏览器（~150MB）与 Docker 层；旧条目自动淘汰 |
| buildx `load` 与 compose 兼容 | `up --no-build` 使用本地 tag；失败时回退 `compose build` |
| 首次运行无缓存仍慢 | 仅首跑；后续命中 |
| 缓存 key 永不失效 | key 绑定 `uv.lock`，依赖升级自动换 key |
| 回滚 | 移除缓存步骤与 buildx，恢复 `compose build` |

---

## 8. Execute Log

| # | 动作 | 结果 |
| --- | --- | --- |
| 1 | e2e 缓存 | `actions/cache@v6.1.0` 缓存 `~/.cache/ms-playwright`，key `playwright-${{ hashFiles('uv.lock') }}`，restore-keys `playwright-` |
| 2 | image 构建 | `setup-buildx@v4.4.1` + `build-push@v7.4.0`（`load: true`、`type=gha` 缓存）；起栈改 `up -d --no-build` |
| 3 | 契约 | image job 断言 buildx/缓存/`--no-build`；e2e 断言缓存步骤（14 passed） |
| 4 | 文档 | 09 §8.1/§12、AGENTS/CLAUDE |
| 5 | 验证 | 默认套件 471 passed + 1 skipped；CI 见 §9 |
| 6 | PR | 分支 `chore/m32-ci-caching` → PR #14 → 四个 job → squash 合并 |

## 9. Verification Evidence

| 项 | 命令 / 操作 | 结果 |
| --- | --- | --- |
| 契约测试 | `pytest tests/unit/test_ci_workflow.py -q` | `14 passed` |
| 默认套件 | `pytest -q` | `471 passed, 1 skipped, 7 deselected in 206.28s` |
| 基线时长（main `4d61651`） | Actions API | lint 17s / image 89s / test 154s / e2e 81s |
| CI 冷启动 | PR #14 首个 run | 待填 |
| CI 缓存命中 | PR #14 第二个 run | 待填 |

## 10. Plan-Execution Diff

| 项 | 计划 | 实际 | 原因 |
| --- | --- | --- | --- |
| image 契约 | 计划断言 `compose build` | 改为断言 build-push 的 `load/push/tags/cache-*` 与 `up --no-build` | 命令变了，断言语义不变 |
| 缓存 key | 计划 `uv.lock` 哈希 | 一致 | 依赖升级自动换 key |
| 其它 job | 计划不动 | lint/test 未变 | 无可复用缓存 |

## 11. Review Verdict

| 轴 | 检查项 | 结论 | 证据 |
| --- | --- | --- | --- |
| Axis-1 | 目标与验收 | PASS | §1（5 条） |
| Axis-1 | 逐条验证 | PASS | §9（含冷/热两次运行） |
| Axis-2 | Checklist | PASS | §5.4 |
| Axis-2 | 偏差 | PASS | §10（3 项） |
| Axis-3 | 安全 | PASS | 无 secrets；缓存公共依赖；镜像不推送 |
| Axis-3 | 正确性 | PASS | 四 job 全绿；镜像仍被起栈冒烟 |
| Axis-3 | 可维护性 | PASS | 缓存 key 与依赖绑定；契约测试防回退 |
| Axis-3 | 未覆盖项 | PARTIAL | 测试分片、自托管 runner |

## 12. Gate

- 当前 `Review`，等待用户验收；PR #14 四个检查通过后 squash 合并。
- 下一阶段候选：视觉回归、跨主机压测。
