# Reportify M33 · 布局回归检查 — Spec

> 层级：Chore Spec（前端布局门）
> 依据：`AGENTS.md` §8（API/UI 验证）、`docs/architecture/07-api-and-ui.md` §7.4、`static/app.css`、M28 夹具。
> 前置：M0–M32 已实现。浏览器 E2E 只断言「元素存在」；表格变宽、卡片撑破内容列、导航缺项这类
> 布局退化不会被发现。

---

## 0. 状态

| 字段 | 值 |
| --- | --- |
| Phase | `Review` |
| Status | `IMPLEMENTED`（等待用户验收） |
| Approval | 目标轮次指令（2026-12-06，round 10） |
| 任务单元 | 桌面视口布局不变量、卡片越界检查、文档 |
| 不包含 | 像素级截图基线（依赖渲染平台）、移动端适配、视觉设计评审 |

**Done Contract**：在 1280×800 与 1024×768 两个桌面视口下，10 个页面均无横向滚动、导航 10 项齐全、
标题非空、无 JS 错误，且卡片不越出内容列；E2E 全套与默认套件保持全绿。

---

## 1. 目标与验收

1. `tests/e2e/test_layout.py`：
   - 参数化两个桌面视口，逐页断言 `.sidebar` 可见、`.topbar h1` 非空、`.nav-item` 数量为 9
     （`layout.html` 的导航项数，不含 `/`）；
   - 断言 `documentElement.scrollWidth <= clientWidth + 1`（无横向滚动）；
   - 收集 `pageerror` 并断言为空。
2. 卡片越界检查：在 1024px 下 `/reports` 的 `.card` 右边界不超出 `main.page`。
3. 默认套件不跑 e2e；e2e job 覆盖新用例。
4. `ruff` / 默认套件 / e2e 全绿；PR 四个 job 全绿后合并。

---

## 2. In / Out of Scope

**In**：桌面布局不变量、卡片越界、文档与状态。

**Out**：像素基线截图（跨平台字体差异，需固定渲染机）；手机/平板适配（控制台定位为桌面工具）；
颜色/间距设计评审；可访问性审计。

---

## 3. Research Findings

| 事实 | 结论 | 影响 |
| --- | --- | --- |
| `.content { flex:1; min-width:0 }`，侧栏固定 220px | 内容列不会因 flex 撑破 | 溢出只可能来自内部表格/长文本 |
| `.grid.two` 在 ≤1000px 折叠为单列 | 1024 已接近断点 | 两个视口覆盖折叠前后 |
| 表格 `width:100%` 且无 `overflow-x` | 宽内容可能撑破卡片 | 越界检查有必要 |
| 侧栏导航项由 `layout.html` 固定列表渲染 | 数量是稳定契约 | 断言 9 项 |
| 像素基线需同一渲染平台 | 跨平台会误报 | 选择语义不变量而非截图 |

来源：`static/app.css`、`templates/layout.html`、M28/M29 E2E。

---

## 4. Open Questions（默认决策）

| # | 问题 | 决策 |
| --- | --- | --- |
| Q1 | 是否做像素基线 | 不做；用布局不变量 |
| Q2 | 视口 | 1280×800、1024×768 |
| Q3 | 移动端 | 明确不做（桌面控制台） |
| Q4 | 导航项数 | 9（`analysis..memory`） |
| Q5 | 数据准备 | 复用 session 内已有数据；页面空态也要满足不变量 |

---

## 5. Plan（Contract）

### 5.1 File Changes

| 路径 | 动作 | 内容 |
| --- | --- | --- |
| `tests/e2e/test_layout.py` | 新增 | 两视口逐页不变量 + 卡片越界 |
| `docs/architecture/09-engineering.md` | 更新 | §8 端到端行、§12 |
| `AGENTS.md`、`CLAUDE.md` | 更新 | 状态与基线 |
| `mydocs/specs/2026-12-06_13-50_Reportify-M33-Layout-Regression.md` | 新增 | 本文件 |

### 5.2 关键片段

```python
metrics = page.evaluate(
    """() => ({
        scrollWidth: document.documentElement.scrollWidth,
        clientWidth: document.documentElement.clientWidth,
    })"""
)
assert metrics["scrollWidth"] <= metrics["clientWidth"] + 1
```

### 5.3 行为细节

- `/` 会 302 到 `/analysis`，同样纳入检查。
- 每个视口新建 context（独立 viewport），避免会话间视口串扰。
- 越界检查容差 1px，避免亚像素误差。

### 5.4 Checklist

- [ ] 1. 布局不变量用例。
- [ ] 2. 本机 e2e 全绿。
- [ ] 3. 文档与状态。
- [ ] 4. CI 四 job 全绿并合并。

---

## 6. 验证方式

| 项 | 命令 / 操作 | 期望 |
| --- | --- | --- |
| 新用例 | `pytest -m e2e tests/e2e/test_layout.py -q` | 3 passed |
| e2e 全量 | `pytest -m e2e tests/e2e -q` | 10 passed |
| 默认套件 | `pytest -q` | 不含 e2e，仍全绿 |
| CI | 四个 job | 全部 success |

---

## 7. 风险与回滚

| 风险 | 缓解 |
| --- | --- |
| 视口差异导致误报 | 只断言溢出与结构，不断言像素 |
| 页面数据变化影响 | 只依赖空态/已有数据，不依赖具体值 |
| 断言过严 | 1px 容差；导航项数由模板契约决定 |
| 回滚 | 删除用例，不影响其他测试 |

---

## 8. Execute Log

| # | 动作 | 结果 |
| --- | --- | --- |
| 1 | 用例 | `test_layout.py`：两视口 × 10 页面不变量 + 卡片越界 |
| 2 | 验证 | 单文件 3 passed；e2e 全套 10 passed |
| 3 | 文档 | 09 §8/§12、AGENTS/CLAUDE |
| 4 | PR | 分支 `test/m33-layout-regression` → PR #15 → 四个 job → squash 合并 |

## 9. Verification Evidence

| 项 | 命令 / 操作 | 结果 |
| --- | --- | --- |
| 新用例 | `pytest -m e2e tests/e2e/test_layout.py -q` | `3 passed in 8.53s` |
| e2e 全量 | `pytest -m e2e tests/e2e -q` | `10 passed in 13.77s` |
| 默认套件 | `pytest -q` | `471 passed, 1 skipped, 10 deselected in 200.74s` |
| 静态检查 | `uv run ruff check .` / `format --check .` | 通过 |
| CI | run `47615318580`（PR #15） | `lint` / `image` / `test`（`472 passed, 10 deselected`）/ `e2e`（`10 passed in 12.86s`）全部 success |

## 10. Plan-Execution Diff

| 项 | 计划 | 实际 | 原因 |
| --- | --- | --- | --- |
| 用例数 | 计划 3 条 | 3 条 | 与计划一致 |
| 导航项数 | 计划 9 | 9 | `layout.html` 导航项 |
| 视口 | 计划 2 个 | 2 个 | 与计划一致 |

## 11. Review Verdict

| 轴 | 检查项 | 结论 | 证据 |
| --- | --- | --- | --- |
| Axis-1 | 目标与验收 | PASS | §1（4 条） |
| Axis-1 | 逐条验证 | PASS | §9 |
| Axis-2 | Checklist | PASS | §5.4 |
| Axis-2 | 偏差 | PASS | §10 |
| Axis-3 | 安全 | PASS | 只读页面检查 |
| Axis-3 | 正确性 | PASS | 两视口全部页面通过；越界检查通过 |
| Axis-3 | 可维护性 | PASS | 不依赖像素基线，平台无关 |
| Axis-3 | 未覆盖项 | PARTIAL | 移动端、视觉设计评审 |

## 12. Gate

- 当前 `Review`，等待用户验收；PR #15 四个检查通过后 squash 合并。
- 剩余 backlog：跨主机压测（需多机环境）。
