# Reportify M34 · 工程卫生包 — Spec

> 层级：Chore Spec（工程门禁）
> 依据：`AGENTS.md` §8（验证要求）、`docs/architecture/09-engineering.md` §5 / §6 / §8 / §8.1。
> 前置：M0–M33 已实现并合并。功能面无 TODO/FIXME，但「完成的证据链」有四处破口：
> `.env.example` 与 `Settings` 漂移、覆盖率目标只写在文档里、迁移只有升级测试、依赖无自动更新。

---

## 0. 状态

| 字段 | 值 |
| --- | --- |
| Phase | `Review` |
| Status | `IMPLEMENTED`（等待用户验收） |
| Approval | 用户 2026-12-06 回复 `Plan Approved`（round 1） |
| 任务单元 | `.env.example` 同步 + 覆盖率门禁 + 迁移降级往返 + dependabot + 文档回写 |
| 不包含 | 备份/恢复脚本（09 §6 一句话，留作后续）、CodeMap、38 条 Open Questions 收敛 |

**Done Contract**：四条缺口各有可执行的门禁或测试兜住，且四条门禁在 CI 的 `test` / `lint` job 里真实运行；
本机全量套件、ruff、覆盖率门禁全绿；PR 四个 job 全绿后 squash 合并。

---

## 1. 目标与验收

1. **配置单一来源**：`.env.example` 覆盖 `Settings` 的全部字段；新增 `tests/unit/test_env_example.py`
   双向校验（缺项 / 拼写漂移都会失败）。
2. **覆盖率门禁落地**：`pytest-cov` 进入 dev 依赖；CI `test` job 跑 `--cov=reportify` 并执行
   `coverage report --include=<安全与 Runtime 范围> --fail-under=70`；本地默认 `pytest -q` 不加载 coverage（保持速度）。
3. **迁移降级可验证**：新增 `tests/integration/test_migration_roundtrip.py`，在独立探针库上跑
   `upgrade head → downgrade base → upgrade head` 往返，并断言表存在/消失。
4. **依赖自动更新**：新增 `.github/dependabot.yml`（uv / github-actions / docker 三个生态），
   由 `tests/unit/test_dependabot.py` 约束关键属性（版本、生态、频率、PR 上限、目标分支）。
5. **文档同步**：09 §5/§6/§8/§8.1 与 `AGENTS.md` / `CLAUDE.md` 的验证要求反映新增门禁。
6. 上述门禁的阈值必须来自实测：现有基线 **整体 87%（7457 stmts / 963 miss）**，
   **security + runtime 92%（895 / 73）**，故 70% 阈值有 22 点余量。
7. `ruff check` / `ruff format --check` / 全量 `pytest -q` 全绿；PR 四个 job 全绿后合并。

---

## 2. In / Out of Scope

**In**：`.env.example` 同步与契约测试、覆盖率配置与 CI 门禁、迁移降级往返测试、dependabot 配置与测试、文档回写。

**Out**：
- 备份/恢复脚本与演练（09 §6 只写了一句，需要与部署形态一起定，单独成阶段）。
- `mydocs/codemap/` 生成（M35）。
- 9 篇架构文档 38 条 Open Questions 的逐条收敛（M35）。
- 提高覆盖率本身：本阶段只固化门禁与基线，不补测试冲数字。
- 依赖升级：dependabot 只负责开 PR，本阶段不合并任何依赖升级。

---

## 3. 现状（Research）

| 事实 | 证据 |
| --- | --- |
| `Settings` 有 50 个字段，`.env.example` 缺 4 个：`history_char_budget` / `history_keep_recent` / `history_digest_chars`（M14 压缩）、`otel_exporter_otlp_endpoint`（09 §10 可观测） | `src/reportify/core/config.py:61-63,105`；`.env.example` 全文 |
| 无任何测试约束 `.env.example` | `grep env.example tests/` 为空 |
| 文档定「核心安全与 Runtime ≥70%，整体不设硬指标」，但 `pyproject.toml` 无 coverage 配置，CI 无 `--cov` | `docs/architecture/09-engineering.md:210`；`pyproject.toml [tool.pytest.ini_options]`；`.github/workflows/ci.yml:86` |
| 实测基线：整体 87%，security+runtime 92% | `pytest --cov=reportify`（2026-12-06，471 passed） |
| 11 个迁移全部写了非空 `downgrade()`，但没有任何降级测试 | `src/reportify/db/migrations/versions/*.py`；`tests/integration/test_migrations.py` 只有 `command.upgrade(config, "head")` |
| `.github/` 只有 `ci.yml` 与 PR 模板，无 dependabot 配置 | `Get-ChildItem .github -Recurse` |
| `.gitignore` 已忽略 `.coverage`，未忽略 `coverage.xml` | `.gitignore:11` |

安全与 Runtime 的实际范围（覆盖率门禁要覆盖的文件）：

| 文件 | 职责 |
| --- | --- |
| `src/reportify/core/ssrf.py` | SSRF 校验（架构硬约束 7） |
| `src/reportify/modules/security/secrets.py` | 凭证加密与脱敏 |
| `src/reportify/modules/runtime/*.py` | 工具循环、预算、取消、审批恢复、上下文压缩 |
| `src/reportify/modules/connectors/query_builder.py` | 只读查询构造（禁止 LLM 生成 SQL 的落点） |

---

## 4. 方案

### 4.1 `.env.example` 同步（§5 配置）

补 4 个变量，位置跟随语义分组：`history_*` 放进 Run budgets 段，`OTEL_EXPORTER_OTLP_ENDPOINT` 新增 Observability 段（注释形式，默认关闭）。

契约测试 `tests/unit/test_env_example.py`：

1. `test_every_setting_is_documented`：对 `Settings.model_fields` 的每个字段名 `f`，断言
   `REPORTIFY_<F>` 在 `.env.example` 中出现在行首（允许 `# ` 注释前缀，因为可选/敏感项以注释示例给出）。
2. `test_no_unknown_variables`：从 `.env.example` 抽出所有 `REPORTIFY_[A-Z0-9_]+`，断言每个都能映射回某个字段
   （`<FIELD>` 或 `<FIELD>_...` 后缀不算），防止拼写漂移与「改了字段名忘了改示例」。
3. 断言 `.env.example` 不含真实密钥形态的值（`sk-` 前缀、长度 > 40 的非占位串）。

失败信息必须点名具体变量，方便修复。

### 4.2 覆盖率门禁（§8 测试策略）

1. `uv add --group dev pytest-cov`（写入 `pyproject.toml` 与 `uv.lock`）。
2. `pyproject.toml` 增加：

```toml
[tool.coverage.run]
source = ["reportify"]

[tool.coverage.report]
skip_covered = true
```

3. `.github/workflows/ci.yml` 的 `test` job 改为两步：

```yaml
- name: Test
  run: uv run --no-sync pytest -q --cov=reportify --cov-report=term-missing --cov-report=xml
- name: Coverage gate (security + runtime >= 70%)
  run: >-
    uv run --no-sync coverage report
    --include="*/core/ssrf.py,*/modules/security/*,*/modules/runtime/*,*/modules/connectors/query_builder.py"
    --fail-under=70
```

4. `addopts` 不动：本地 `pytest -q` 不付 coverage 开销；门禁由 CI 与显式命令承担。
5. `tests/unit/test_ci_workflow.py` 增两条契约：`test_test_job_measures_coverage`（`--cov=reportify` 存在）、
   `test_test_job_enforces_the_coverage_gate`（`--fail-under=70` 且 `include` 含 `security` 与 `runtime`）。

### 4.3 迁移降级往返（§6 数据库与迁移）

`tests/integration/test_migration_roundtrip.py`，同步测试 + `asyncio.run`（与现有一致，避免 pytest-asyncio 事件循环冲突）：

1. 从 `REPORTIFY_TEST_DATABASE_URL` 推导管理连接，创建探针库 `reportify_migration_probe`
   （先 `DROP DATABASE IF EXISTS ... WITH (FORCE)`，再 `CREATE DATABASE`）。
2. `monkeypatch` `REPORTIFY_DATABASE_URL` 指向探针库，`get_settings.cache_clear()`。
3. `command.upgrade(config, "head")` → 断言 `workspace_audit`、`task_run` 存在，`alembic_version` 有值。
4. `command.downgrade(config, "base")` → 断言上述表为 `NULL`（`to_regclass` 返回 NULL），`alembic_version` 无行。
5. 再 `command.upgrade(config, "head")` → 断言表回到存在状态（验证降级后仍可升级，即双向可逆）。
6. `finally`：`DROP DATABASE ... WITH (FORCE)`，不污染共享测试库。
7. 无 `REPORTIFY_TEST_DATABASE_URL` 时整体 skip（与 `test_migrations.py` 同策略）。
8. 探针库依赖角色具备 `CREATEDB`（本地容器与 CI 的 `reportify` 都是超级用户）；若创建失败，测试直接失败并打印原因，不静默跳过。

### 4.4 dependabot（§4 依赖与工具链）

`.github/dependabot.yml`：`version: 2`，三个生态（`uv` / `github-actions` / `docker`），`weekly`，
`open-pull-requests-limit: 5`，`target-branch: main`，`uv` 分 `python-runtime` 与 `python-dev` 两个 group，
统一 `labels: ["dependencies"]`。

`tests/unit/test_dependabot.py`：断言版本、生态集合、三个 `schedule.interval == "weekly"`、
PR 上限 ≤5、`target-branch == "main"`、`uv` 条目带 `groups`。

### 4.5 文档回写（Reverse Sync）

| 文件 | 改动 |
| --- | --- |
| `docs/architecture/09-engineering.md` §5 | 规则补一条：`.env.example` 与 `Settings` 由 `tests/unit/test_env_example.py` 强制同步（M34） |
| 09 §6 | 迁移行补：`downgrade base` 往返由 `test_migration_roundtrip.py` 验证（M34） |
| 09 §8 | 「覆盖率目标」行改为已落地：门禁范围与命令，基线 92% / 整体 87%（M34） |
| 09 §8.1 | 表格与约束补：`test` job 分两步、dependabot |
| `AGENTS.md` / `CLAUDE.md` | 基线行补 M34；§8 验证要求表补「迁移需升级**与降级**往返」「覆盖率门禁」 |

---

## 5. Plan

| # | 步骤 | 产出 | 检查点 |
| --- | --- | --- | --- |
| 1 | 落盘本 Spec | `mydocs/specs/2026-12-06_14-35_...M34-Engineering-Hygiene.md` | 用户回 `Plan Approved` |
| 2 | `.env.example` 补 4 项 + `test_env_example.py` | 配置同步与双向契约 | 新测试先红后绿 |
| 3 | `pytest-cov` + `[tool.coverage.*]` + CI 两步 + `test_ci_workflow.py` 两条 | 覆盖率门禁 | 本地跑 CI 同样的命令，打印 92% |
| 4 | `test_migration_roundtrip.py` | 降级往返 | 探针库自动创建/回收，测试绿 |
| 5 | `.github/dependabot.yml` + `test_dependabot.py` | 依赖自动更新 | YAML 契约测试绿 |
| 6 | 文档回写（09 + AGENTS/CLAUDE）+ `.gitignore` 补 `coverage.xml` | 文档同步 | 无悬空描述 |
| 7 | 全量验证 | 证据表 | ruff / pytest / coverage gate 全绿 |
| 8 | 分支 `chore/m34-engineering-hygiene` → PR → 四 job → squash 合并 | 合并提交 | CI 全绿 |

### 5.4 Checklist

- [ ] `.env.example` 无缺项、无未知变量
- [ ] `pytest-cov` 在 dev group，`uv.lock` 已更新
- [ ] CI `test` job 有两步，`--fail-under=70` 且 include 覆盖 ssrf/security/runtime/query_builder
- [ ] 本地 `pytest -q` 仍不加载 coverage（addopts 未改）
- [ ] 降级往返测试用独立库，跑完不残留
- [ ] dependabot 三生态、weekly、limit ≤5
- [ ] 09 与 AGENTS/CLAUDE 已同步
- [ ] PR 描述含 Spec 链接与证据

---

## 6. 验证方式

| 项 | 命令 | 期望 |
| --- | --- | --- |
| 静态 | `uv run ruff check .` / `uv run ruff format --check .` | 通过 |
| 全量套件 | `uv run pytest -q` | 471 passed + 新增用例，无 failed |
| 覆盖率 | `uv run --no-sync coverage report --include="..." --fail-under=70`（先跑一次 `pytest --cov`） | `TOTAL ≥ 70%`，打印实际值 |
| 降级往返 | `uv run pytest tests/integration/test_migration_roundtrip.py -q` | 1 passed |
| 配置契约 | `uv run pytest tests/unit/test_env_example.py -q` | 3 passed |
| dependabot | `uv run pytest tests/unit/test_dependabot.py -q` | 1 passed |
| CI | PR #16 的 `lint` / `test` / `image` / `e2e` | 四个 success |

---

## 7. 风险与回滚

| 风险 | 缓解 |
| --- | --- |
| 门禁阈值把 CI 变红 | 阈值 70% 取自文档既有目标，实测 92%，余量 22 点；Execute 时先本地跑同一命令 |
| coverage 拖慢本地套件 | 不进 `addopts`，只在 CI 与显式命令启用 |
| 降级测试破坏共享测试库 | 独立探针库 + `WITH (FORCE)` 回收 + `finally` 清理 |
| 降级暴露真实断链 | 这正是目标；若 `downgrade base` 失败，先修迁移（修迁移属本阶段范围） |
| dependabot 噪声 | 分 group、limit 5、不自动合并 |
| `uv lock` 漂移导致 CI `--frozen` 失败 | 提交 `pyproject.toml` 与 `uv.lock` 同一 commit |
| 回滚 | 整体 revert 该 squash 提交；门禁与测试互为独立文件，可单独回退 |

---

## 8. Execute Log

| # | 动作 | 结果 |
| --- | --- | --- |
| 1 | 分支 `chore/m34-engineering-hygiene` | 基于 `5411ab7`（M33 合并点） |
| 2 | `.env.example` 补 4 项 + `tests/unit/test_env_example.py` | 3 passed；首跑先红：`REPORTIFY_DEEPSEEK_BASE_URL` 未被识别——正则 `\s*` 会跨行吞掉空值行（`# FOO=` 后接下一行），改 `[ \t]*` + `[^\n]*` 后绿 |
| 3 | `uv add --group dev pytest-cov`（7.1.0 / coverage 7.18.0）、`[tool.coverage.*]`、CI `test` job 拆两步、`test_ci_workflow.py` +2 条 | 16 passed |
| 4 | `tests/integration/test_migration_roundtrip.py` | 1 passed（4.30s）；探针库 `reportify_migration_probe` 自动创建/回收，`pg_database` 无残留 |
| 5 | `.github/dependabot.yml` + `tests/unit/test_dependabot.py` | 5 passed |
| 6 | 文档回写：09 §5/§6/§8/§8.1、`AGENTS.md` §1/§4/§8、`CLAUDE.md`、`.gitignore`（`coverage.xml` / `.coverage.*`） | — |
| 7 | 全量验证 | 见 §9 |
| 8 | 分支推送 → PR → 四个 job → squash 合并 | 见 §9 |

## 9. Verification Evidence

| 项 | 命令 / 操作 | 结果 |
| --- | --- | --- |
| 静态检查 | `uv run ruff check .` / `uv run ruff format --check .` | `All checks passed!` / `285 files already formatted` |
| 全量套件 | `uv run pytest -q` | `482 passed, 1 skipped, 10 deselected in 240.80s`（+11 条新用例） |
| 覆盖率采集 | `uv run pytest -q --cov=reportify --cov-report=term-missing` | 整体 `7457 stmts / 949 miss` = **87%** |
| 覆盖率门禁 | `uv run coverage report --include="*/core/ssrf.py,*/modules/security/*,*/modules/runtime/*,*/modules/connectors/query_builder.py" --fail-under=70` | **91%**（`1078 / 92`），exit 0；明细：`ssrf.py` 82%、`query_builder.py` 89%、`runtime.py` 90%、`context.py` 97%、`secrets.py` 91% |
| 配置契约 | `uv run pytest tests/unit/test_env_example.py -q` | 3 passed |
| 迁移往返 | `uv run pytest tests/integration/test_migration_roundtrip.py -q` | 1 passed（`upgrade head → downgrade base → upgrade head` 表数归零后复原） |
| dependabot | `uv run pytest tests/unit/test_dependabot.py -q` | 5 passed |
| CI 契约 | `uv run pytest tests/unit/test_ci_workflow.py -q` | 16 passed（含新增 2 条） |
| 探针库回收 | `docker exec reportify-postgres-1 psql -U reportify -d postgres -c "SELECT datname FROM pg_database WHERE datname LIKE 'reportify%'"` | 仅 `reportify` |
| CI | PR #16（run `47619512490`，head `95ccbf5`） | 四个 job 全 success；`test` job：`483 passed, 10 deselected in 159.55s`，覆盖率步骤 `TOTAL 7457 940 87%`，门禁 `TOTAL 1078 92 91%`；`e2e`：`10 passed in 12.51s`；`lint`：`All checks passed!` |
| 合并 | PR #16 → squash | `7c1d197 chore(m34): pin config sync, coverage gate, migration reversibility and dependabot (#16)` |

## 10. Plan-Execution Diff

| 项 | 计划 | 实际 | 原因 |
| --- | --- | --- | --- |
| 覆盖率报告格式 | `term-missing` + `xml` | 只保留 `term-missing` | `coverage.xml` 没有任何消费方（无 artifact 上传、无趋势服务），写出即死文件 |
| 门禁基线口径 | 计划引用「security+runtime 92%」 | 门禁口径 **91%** | 门禁把 `ssrf.py`（82%）与 `query_builder.py`（89%）一并纳入分母，比原口径更严 |
| 新增用例数 | 预计 3+1+1+2 | 11 条（3+1+5+2） | `test_dependabot.py` 拆成 5 条独立断言，便于定位失败原因 |
| 覆盖率整体 | 87% | 87%（miss 963 → 949） | 新增迁移往返测试顺带覆盖了迁移里的降级分支 |
| 迁移往返断言 | 表存在/消失 | 另加「表总数归零」与「`alembic_version` 行数归零」 | 单表断言会漏掉「残留了别的表」这类半降级 |

## 11. Review Verdict

| 轴 | 检查项 | 结论 | 证据 |
| --- | --- | --- | --- |
| Axis-1 | 目标与验收（7 条） | PASS | §1 逐条有 §9 证据对应 |
| Axis-1 | 逐条验证 | PASS | §9 十行，全部本机可复现 |
| Axis-2 | Checklist（§5.4） | PASS | 8 项全勾，无跳过 |
| Axis-2 | 偏差 | PASS | §10 五条偏差均已记录并说明 |
| Axis-3 | 安全 | PASS | 新测试只读配置/只读 schema；降级只在独立探针库执行 |
| Axis-3 | 正确性 | PASS | `downgrade base` 真的能跑通——11 条迁移全部可逆（此前从未验证过） |
| Axis-3 | 可维护性 | PASS | 四条门禁各由独立契约测试守住，失败信息点名具体文件/变量 |
| Axis-3 | 未覆盖项 | PARTIAL | 备份/恢复脚本、CodeMap、Open Questions 收敛——均为本阶段声明的 out of scope |

## 12. Gate

- 已合并：PR #16 → `7c1d197`（squash）。四个 job 全 success（run `47619512490`）。
- Phase 保持 `Review`，等待用户验收。
- 后续 backlog：备份/恢复 runbook（09 §6 仍只有一句话）、`mydocs/codemap/`、30 余条 Open Questions 收敛、跨主机压测。

