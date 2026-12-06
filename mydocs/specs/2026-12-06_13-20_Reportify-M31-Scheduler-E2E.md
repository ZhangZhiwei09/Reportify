# Reportify M31 · 定时任务浏览器闭环 — Spec

> 层级：Chore Spec（前端覆盖补强）
> 依据：`AGENTS.md` §8（API/UI 验证）、`docs/architecture/07-api-and-ui.md` §7.1、`templates/scheduler.html`、
> `static/views/scheduler.js`、M28（浏览器 E2E 夹具）。
> 前置：M0–M30 已实现。`/scheduler` 的创建、立即运行、暂停、删除只有 API 层测试；页面脚本未被浏览器验证过。

---

## 0. 状态

| 字段 | 值 |
| --- | --- |
| Phase | `Review` |
| Status | `IMPLEMENTED`（等待用户验收） |
| Approval | 目标轮次指令（2026-12-06，round 8） |
| 任务单元 | 定时任务页 E2E（建任务 → 立即运行 → 运行数 → 删除）、文档 |
| 不包含 | 真实 Cron 等待、跨时区边界、视觉回归、调度器进程级重启测试 |

**Done Contract**：在真实 Chromium 上完成「API 准备任务 → 页面建定时任务 → 立即运行 → 运行数变 1 →
删除」闭环，且全页无 JS 错误。

---

## 1. 目标与验收

1. 新增 E2E 用例（`tests/e2e/test_scheduler_flow.py`）：
   - 用 `page.request` 创建会话并发送一条消息，轮询 run 到终态，取 `task_id`；
   - 打开 `/scheduler`，填写任务 ID 与 Cron `*/5 * * * *`，提交后表格出现该行；
   - 点击「立即运行」，等待 `运行数` 变为 1；
   - 处理 `window.confirm` 后删除，行消失；
   - 全过程无 `pageerror`。
2. 默认套件仍不含 e2e；e2e job 覆盖新用例。
3. `ruff` / 全量 / e2e 全绿；PR 四个 job 全绿后合并。

---

## 2. In / Out of Scope

**In**：单条 E2E 闭环、必要的等待辅助、文档与状态。

**Out**：真实时钟触发、暂停/启用的浏览器验证（API 已覆盖）、多时区渲染、截图回归。

---

## 3. Research Findings

| 事实 | 结论 | 影响 |
| --- | --- | --- |
| 表单需要 `analysis_task` 的 UUID | 浏览器里拿不到完整 UUID | 用 `page.request` 先建好任务 |
| 创建/运行/删除都有 API 断言，无 UI 断言 | 页面脚本未验证 | 本阶段补浏览器闭环 |
| `立即运行` 后脚本 `load()` 刷新 | 运行数会更新 | 可断言 `run_count` |
| 删除用 `window.confirm` | Playwright 需要 dialog handler | 用例里 accept |
| e2e 服务器 `scheduler_enabled=False` | tick 循环不参与 | 只测手动触发，不依赖时钟 |

来源：`static/views/scheduler.js`、`templates/scheduler.html`、`api/routes/schedules.py`、M28 Spec。

---

## 4. Open Questions（默认决策）

| # | 问题 | 决策 |
| --- | --- | --- |
| Q1 | 任务从哪来 | `page.request` 建会话 + 发消息，取返回的 `task_id` |
| Q2 | Cron | `*/5 * * * *`（合法且 5 分钟内不会自动触发） |
| Q3 | 运行数断言 | 轮询行内第 7 列文本变为 `1` |
| Q4 | 删除确认 | `page.on("dialog", accept)` |
| Q5 | 失败诊断 | 断言前等待具体元素/文本，避免固定 sleep |

---

## 5. Plan（Contract）

### 5.1 File Changes

| 路径 | 动作 | 内容 |
| --- | --- | --- |
| `tests/e2e/test_scheduler_flow.py` | 新增 | 一条闭环用例 |
| `docs/architecture/09-engineering.md` | 更新 | §8 端到端行、§12 进度 |
| `AGENTS.md`、`CLAUDE.md` | 更新 | 状态与基线 |
| `mydocs/specs/2026-12-06_13-20_Reportify-M31-Scheduler-E2E.md` | 新增 | 本文件 |

### 5.2 关键片段

```python
def test_scheduler_create_run_now_and_delete(console) -> None:
    page = console.page
    conversation = page.request.post("/api/v1/conversations", data="{}", headers=JSON).json()
    sent = page.request.post(f"/api/v1/conversations/{conversation['id']}/messages", ...).json()
    _wait_run(page, sent["run_id"])

    page.goto("/scheduler")
    page.fill("#schedule-task", sent["task_id"])
    page.fill("#schedule-cron", "*/5 * * * *")
    page.click("#schedule-form button[type=submit]")
    row = page.locator("#schedule-rows tr", has_text="*/5 * * * *")
    expect(row).to_be_visible()
```

### 5.3 行为细节

- 运行数断言用 `expect(row.locator("td").nth(6)).to_have_text("1")`，超时 15s。
- 删除前注册 dialog handler；点击后 `expect(row).to_have_count(0)`。
- 用例结束时无残留 schedule（删除成功即可），不影响其他 e2e 用例。

### 5.4 Checklist

- [ ] 1. E2E 用例。
- [ ] 2. 本机 e2e 全绿。
- [ ] 3. 文档与状态。
- [ ] 4. CI 四 job 全绿并合并。

---

## 6. 验证方式

| 项 | 命令 / 操作 | 期望 |
| --- | --- | --- |
| e2e | `pytest -m e2e tests/e2e -q` | 7 passed |
| 默认套件 | `pytest -q` | 不含 e2e，仍全绿 |
| 静态 | `ruff check` / `format --check` | 通过 |
| CI | 四个 job | 全部 success |

---

## 7. 风险与回滚

| 风险 | 缓解 |
| --- | --- |
| 手动运行依赖模型 | e2e 服务器注入脚本模型，立即成功 |
| 删除确认阻塞 | 先注册 dialog handler |
| 行定位歧义 | 以 Cron 文本定位唯一行 |
| 回滚 | 删除用例，不影响其他测试 |

---

## 8. Execute Log

| # | 动作 | 结果 |
| --- | --- | --- |
| 1 | 用例 | `tests/e2e/test_scheduler_flow.py`：API 建任务 → 页面建定时任务 → 立即运行 → 运行数 1 → 删除 |
| 2 | 等待策略 | run 状态轮询、行按 Cron 文本定位、运行数按第 7 列断言、删除前注册 dialog handler |
| 3 | 文档 | 09 §8/§12、AGENTS/CLAUDE |
| 4 | 验证 | 单条 8.28s；整套 e2e 7 passed；默认套件 470 passed |
| 5 | PR | 分支 `feat/m31-scheduler-e2e` → PR #13 → 四个 job → squash 合并 |

## 9. Verification Evidence

| 项 | 命令 / 操作 | 结果 |
| --- | --- | --- |
| 新用例 | `pytest -m e2e tests/e2e/test_scheduler_flow.py -q` | `1 passed in 8.28s` |
| e2e 全量 | `pytest -m e2e tests/e2e -q` | `7 passed in 10.97s` |
| 默认套件 | `pytest -q` | `470 passed, 1 skipped, 7 deselected in 205.69s` |
| 静态检查 | `uv run ruff check .` / `format --check .` | 通过 |
| CI | run `47611805580`（PR #13） | `lint` / `image` / `test`（`471 passed, 7 deselected`）/ `e2e`（`7 passed in 12.66s`）全部 success |

## 10. Plan-Execution Diff

| 项 | 计划 | 实际 | 原因 |
| --- | --- | --- | --- |
| JSON 请求 | 计划 `page.request.post(json=…)` | 用 `data=json.dumps(...)` + 头 | 当前 Playwright Python 无 `json` 关键字 |
| 运行数定位 | 计划按列断言 | 一致（第 7 列） | 表头固定 |
| 删除确认 | 计划 accept dialog | 一致（`page.once`） | — |
| 用例数 | 计划 1 条 | 1 条 | 与计划一致 |

## 11. Review Verdict

| 轴 | 检查项 | 结论 | 证据 |
| --- | --- | --- | --- |
| Axis-1 | 目标与验收 | PASS | §1（3 条） |
| Axis-1 | 逐条验证 | PASS | §9（5 项） |
| Axis-2 | Checklist | PASS | §5.4 |
| Axis-2 | 偏差 | PASS | §10（4 项） |
| Axis-3 | 安全 | PASS | 测试库；无外网；仅测试文件 |
| Axis-3 | 正确性 | PASS | 建/跑/删闭环在真实浏览器中通过 |
| Axis-3 | 可维护性 | PASS | 用例自清理，按文本定位避免序号耦合 |
| Axis-3 | 未覆盖项 | PARTIAL | 真实时钟触发、暂停/启用 UI |

**Overall Verdict：PASS**。定时任务页从「只有 API 测试」补齐为浏览器闭环覆盖。

## 12. Gate

- 当前 `Review`，等待用户验收；PR #13 四个检查通过后 squash 合并。
- 下一阶段候选：视觉回归、跨主机压测。
