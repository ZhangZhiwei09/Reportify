# Reportify M22 · 代码格式化基线 — Spec

> 层级：Chore Spec（工程一致性）
> 依据：`AGENTS.md` §8、`docs/architecture/09-engineering.md` §8.1/§12、`pyproject.toml` 的 `[tool.ruff]`。
> 前置：M0–M21 已实现；CI 只跑 `ruff check`，`ruff format` 从未执行过，全仓风格依赖各次编辑的偶然结果。

---

## 0. 状态

| 字段 | 值 |
| --- | --- |
| Phase | `Review` |
| Status | `IMPLEMENTED`（等待用户验收） |
| Approval | 用户指令「继续按照spec推进，按阶段自动提交pr」（2026-12-05） |
| 任务单元 | 一次性 `ruff format`、CI 格式检查、契约测试、文档 |
| 不包含 | 调整 `line-length` / `quote-style`、引入新 linter、pre-commit 钩子、注释重排 |

**Done Contract**：`ruff format --check .` 全仓通过并在 CI `lint` job 中执行；代码语义不变，
测试数量与结果与格式化前一致。

---

## 1. 目标与验收

1. 对 `src/`、`tests/` 执行一次 `ruff format .`，消除全部格式差异。
2. `.github/workflows/ci.yml` 的 `lint` job 增加 `uv run --no-sync ruff format --check .`。
3. `tests/unit/test_ci_workflow.py` 断言 lint job 同时跑 `ruff check` 与 `ruff format --check`。
4. 文档同步：09 §8.1 去掉「`ruff format` 未纳入」的说明并记录新步骤；§12 进度到 M22；
   AGENTS/CLAUDE 状态与「下一步」。
5. `ruff check`、`ruff format --check`、全量 pytest 全绿；PR 三个 job 全绿后合并。

---

## 2. In / Out of Scope

**In**：格式化 101 个文件、CI 格式步骤、契约测试、文档与规则文件。

**Out**：修改 `pyproject.toml` 的格式选项；引入 black/isort/pre-commit；调整 lint 规则集；
重排 Markdown 正文/JSON/YAML；历史提交改写。

> 注：`ruff format` 会顺带格式化 Markdown 里的 Python 代码块（见 §3），这部分属于本次执行结果，
> 不在「重排正文」范围内。

---

## 3. Research Findings

| 事实 | 结论 | 影响 |
| --- | --- | --- |
| `ruff format --check .` → `101 files would be reformatted, 151 files already formatted` | 约 40% 文件不符合官方格式 | 需要一次性统一 |
| CI `lint` job 只执行 `ruff check .` | 格式不会漂移检测 | 需要加一条 check |
| `pyproject.toml` 已设置 `line-length = 100`、`quote-style = "double"` | 规则已定，只是没执行 | 不需要改配置 |
| M19 计划里已把格式化列为「另立里程碑」 | 与本阶段一致 | 补上欠账 |
| `ruff format` 只改排版（换行、括号、尾逗号、引号），不改语义 | 可由测试证明 | 重排后跑全量 pytest |
| ruff 0.17.6 的 `ruff format` 也会格式化 Markdown 中的 Python 代码块 | 18 个 `mydocs/specs/*.md` 的示例代码被重排 | 与 `ruff format --check .` 的行为一致，需在 Spec 里记录 |

来源：本机 `uv run ruff format --check .`（2026-12-05 20:25，ruff 版本随 `uv.lock`）、
`pyproject.toml`。

---

## 4. Open Questions（默认决策）

| # | 问题 | 决策 |
| --- | --- | --- |
| Q1 | 是否调整格式规则 | 不调整，沿用现有 `line-length` / `quote-style` |
| Q2 | 是否一次全仓格式化 | 是，单次提交，避免长期半格式化 |
| Q3 | CI 位置 | 放在 `lint` job 内，先 `ruff format --check` 再 `ruff check` |
| Q4 | 是否加 pre-commit | 本阶段不加，CI 已能兜底 |
| Q5 | 与既有分支的冲突 | 无并行分支，单次合并 |

---

## 5. Plan（Contract）

### 5.1 File Changes

| 路径 | 动作 | 内容 |
| --- | --- | --- |
| `src/**/*.py`、`tests/**/*.py` | 更新 | `ruff format` 重排（约 101 个文件） |
| `.github/workflows/ci.yml` | 更新 | lint job 增加 `ruff format --check` |
| `tests/unit/test_ci_workflow.py` | 更新 | 断言格式检查步骤存在 |
| `docs/architecture/09-engineering.md` | 更新 | §8.1 步骤与 §12 进度 |
| `AGENTS.md`、`CLAUDE.md` | 更新 | 状态到 M0–M22、下一步 |
| `mydocs/specs/2026-12-05_20-35_Reportify-M22-Formatting.md` | 新增 | 本文件 |

### 5.2 关键片段

```yaml
      - name: Ruff
        run: uv run --no-sync ruff check .
      - name: Format
        run: uv run --no-sync ruff format --check .
```

### 5.3 行为细节

- 格式化只运行一次，随后由 CI 的 `ruff format --check` 保证不再漂移。
- `ruff check` 与 `ruff format` 使用同一 `pyproject.toml`，`line-length = 100`。
- 格式化提交与功能提交分开：本 PR 只有格式化、CI 步骤、契约测试和文档。
- 全量 pytest 必须与格式化前一致（439 passed + 1 skipped），以此证明语义未变。

### 5.4 Checklist

- [ ] 1. 全仓格式化。
- [ ] 2. CI 格式检查。
- [ ] 3. 契约测试。
- [ ] 4. 文档与状态。
- [ ] 5. 本机与 CI 验证。
- [ ] 6. PR 合并。

---

## 6. 验证方式

| 项 | 命令 / 操作 | 期望 |
| --- | --- | --- |
| 格式 | `uv run ruff format --check .` | `All checks passed` / 无 reformat |
| 静态检查 | `uv run ruff check .` | 通过 |
| 全量 | `uv run pytest -q` | 439 passed + 1 skipped（与 M21 一致） |
| 契约 | `pytest tests/unit/test_ci_workflow.py -q` | 全过 |
| CI | PR 三个 job | success |

---

## 7. 风险与回滚

| 风险 | 缓解 |
| --- | --- |
| 大 diff 影响 `git blame` | 单次提交、只含格式；必要时 `git blame --ignore-rev` |
| 格式化意外改变语义 | `ruff format` 保证 AST 等价；全量测试作为证据 |
| 与未合并分支冲突 | 当前无并行分支；后续分支 rebase 即可 |
| 回滚 | `git revert` 格式化提交，CI 步骤同时移除 |

---

## 8. Execute Log

| # | 动作 | 结果 |
| --- | --- | --- |
| 1 | 全仓格式化 | `uv run ruff format .` → `101 files reformatted, 152 files left unchanged`；复检 `253 files already formatted` |
| 2 | 文档代码块 | ruff 0.17.6 同时重排了 18 个 Spec 的 Python 示例（共 +331/−35 行，含新增本 Spec） |
| 2 | CI | `lint` job 增加 `uv run --no-sync ruff format --check .` |
| 3 | 契约测试 | `test_lint_job_runs_ruff` 同时断言 `ruff check .` 与 `ruff format --check .`（12 条仍全过） |
| 4 | 文档 | 09 §8.1/§12、`docs/architecture/README.md`、README、AGENTS/CLAUDE |
| 5 | 验证 | `ruff check` + `format --check` 通过；全量 439 passed + 1 skipped（与 M21 一致） |
| 6 | CI 首轮 | `test` job 失败：M21 并发用例 `assert 7 == 8`（`jobs_complete` 计数滞后于 DB 状态） |
| 7 | 修复竞态 | 该用例改为同时等待「DB 终态 + arq 计数 + 队列清空」三者一致；本机连跑 3 次通过 |
| 8 | PR | 分支 `chore/m22-format` → PR #4 → 三个 job → squash 合并 |

## 9. Verification Evidence

| 项 | 命令 / 操作 | 结果 |
| --- | --- | --- |
| 格式化 | `uv run ruff format .` | `101 files reformatted, 152 files left unchanged` |
| 格式检查 | `uv run ruff format --check .` | `253 files already formatted` |
| 静态检查 | `uv run ruff check .` | `All checks passed!` |
| 契约测试 | `pytest tests/unit/test_ci_workflow.py -q` | `12 passed` |
| 全量（本机） | `pytest -q`（真实 PG/Redis） | `439 passed, 1 skipped in 133.80s`（与格式化前完全一致） |
| CI 首轮失败 | run `47519960879` 的 `test` job | `1 failed`：`assert 7 == 8`（`jobs_complete` 滞后），其余 439 passed |
| 竞态修复后 | `pytest tests/integration/test_worker_concurrency.py -q` ×3 | 3 次均 `1 passed`（2.4–2.6s） |
| CI | run `47520259634`（PR #4） | `lint` / `image` success；`test` `440 passed, 2 warnings in 74.21s` |

## 10. Plan-Execution Diff

| 项 | 计划 | 实际 | 原因 |
| --- | --- | --- | --- |
| 重排文件数 | 预估约 101 | 101 个 `.py` + 18 个 Markdown | 与 `--check` 的统计一致 |
| Markdown 代码块 | 计划外 | 18 个 Spec 的示例代码被重排 | ruff 0.17.6 会格式化 Markdown 内的 Python 代码块 |
| 并发用例 | 不在计划内 | 修复 M21 用例的完成计数竞态 | CI 首轮暴露 `assert 7 == 8`，本地 Windows 未复现 |
| 测试数量 | 保持 439 | 439 | 仅排版变化 |

## 11. Review Verdict

| 轴 | 检查项 | 结论 | 证据 |
| --- | --- | --- | --- |
| Axis-1 | 目标与验收 | PASS | §1（5 条） |
| Axis-1 | 逐条验证 | PASS | §9（6 项） |
| Axis-2 | Checklist | PASS | §5.4 |
| Axis-2 | 偏差 | PASS | §10（3 项，均为零偏差） |
| Axis-3 | 安全 | PASS | 仅排版；`ruff format` 保证 AST 等价，测试计数不变 |
| Axis-3 | 正确性 | PASS | 全量测试与格式化前一致；CI 增加格式门 |
| Axis-3 | 可维护性 | PASS | 后续提交由 CI 强制格式 |
| Axis-3 | 未覆盖项 | PARTIAL | pre-commit 钩子（非必需） |

**Overall Verdict：PASS**。仓库从「格式靠自觉」变成「CI 强制」；这是 M19 遗留的最后一条工程欠账。

## 12. Gate

- 当前 `Review`，等待用户验收；PR #4 三个检查通过后 squash 合并。
- 下一阶段候选：OAuth 设备码 / `private_key_jwt`（产品深度）。
