# Reportify M29 · 记忆管理页 — Spec

> 层级：Feature Spec（管理台补全）
> 依据：`AGENTS.md` §9、`docs/architecture/07-api-and-ui.md` §5.6/§6、`modules/memory/*`（M10）、
> `tests/e2e/test_console_smoke.py`（M28）。
> 前置：M0–M28 已实现。长期记忆只有 JSON API（列表/新增/检索/删除），管理台没有入口；
> `07 §6` 的视图表里「长期记忆」一直标为 API-only。

---

## 0. 状态

| 字段 | 值 |
| --- | --- |
| Phase | `Review` |
| Status | `IMPLEMENTED`（等待用户验收） |
| Approval | 目标轮次指令（2026-12-06，round 6） |
| 任务单元 | `/memory` 页面（模板+脚本+路由+导航）、E2E 用例、文档 |
| 不包含 | 语义向量召回、批量导入导出、会话级记忆编辑、权限细化 |

**Done Contract**：管理台 `长期记忆` 页面能新增、检索、删除记忆，E2E 在真实 Chromium 上验证
「新增→列表出现→检索命中→删除后消失」，且 8+1 页面冒烟仍全绿。

---

## 1. 目标与验收

1. `pages.py` 增加 `memory` 页（标题「长期记忆」），布局导航加入入口。
2. `templates/memory.html`：新增表单（内容、类型）、检索表单、记忆列表。
3. `static/views/memory.js`：
   - `GET /memory?limit=100` 渲染列表（内容、类型、scope、时间、删除）；
   - `POST /memory` 新增（`scope=global`）；
   - `GET /memory/search?q=&limit=10` 展示命中；
   - `DELETE /memory/{id}` 删除后刷新。
4. 所有动态文本走 `textContent`（沿用 `RF.el`），不引入 `innerHTML`。
5. E2E：新增用例覆盖新增/检索/删除；`PAGES` 列表加入 `/memory`。
6. `ruff`、默认套件、e2e 全绿；PR 四个 job 全绿后合并。

---

## 2. In / Out of Scope

**In**：页面路由、模板、脚本、导航、E2E 用例、文档与状态。

**Out**：语义向量召回（词面召回不变）、批量导入/导出、会话级记忆的编辑 UI、记忆冲突合并策略、
多用户权限。

---

## 3. Research Findings

| 事实 | 结论 | 影响 |
| --- | --- | --- |
| `/api/v1/memory` 已有 GET/POST/GET search/DELETE | 后端无需改动 | 纯前端 + 路由 |
| `MemoryCreate` 支持 `kind`（fact/preference/definition）与 scope | 表单只需内容+类型，scope 固定 global | 保持简单 |
| `MemoryRead` 含 tags/created_at，`MemoryItem` 只有 id/kind/content | 列表用 Read，检索结果用 Item | 两种渲染 |
| `layout.html` 自动加载 `views/{{ active }}.js` | 新页面天然接入 | 不需要改加载逻辑 |
| `RF.del` 已处理 204 | 删除无需特判 | — |
| M28 的 e2e 夹具可复用 | 新用例只加一个测试函数与一次页面路径 | 成本低 |

来源：`api/routes/memory.py`、`modules/memory/schemas.py`、`templates/layout.html`、`static/api.js`。

---

## 4. Open Questions（默认决策）

| # | 问题 | 决策 |
| --- | --- | --- |
| Q1 | 新建是否允许选 scope | 否，UI 只建全局记忆；会话级记忆由 Agent 写入 |
| Q2 | 检索无结果 | 显示「没有命中」而不是空列表 |
| Q3 | 删除确认 | 直接删除 + toast（单用户本地台，保持轻量） |
| Q4 | 列表上限 | 100（API 上限 200） |
| Q5 | 是否显示 tags | 有则显示，无则省略 |
| Q6 | 页面标题 | 「长期记忆」 |

---

## 5. Plan（Contract）

### 5.1 File Changes

| 路径 | 动作 | 内容 |
| --- | --- | --- |
| `src/reportify/api/routes/pages.py` | 更新 | `memory` 页与标题 |
| `src/reportify/templates/layout.html` | 更新 | 导航项「长期记忆」 |
| `src/reportify/templates/memory.html` | 新增 | 新增表单 / 检索 / 列表 |
| `src/reportify/static/views/memory.js` | 新增 | 列表、新增、检索、删除 |
| `tests/e2e/test_console_smoke.py` | 更新 | PAGES 加 `/memory`；新增记忆用例 |
| `docs/architecture/07-api-and-ui.md`、`09-engineering.md`、`README.md`、`AGENTS.md`/`CLAUDE.md` | 更新 | 视图表、进度、状态 |
| `mydocs/specs/2026-12-06_12-45_Reportify-M29-Memory-Console.md` | 新增 | 本文件 |

### 5.2 关键片段

```javascript
async function load() {
  const items = await RF.get("/memory?limit=100");
  RF.clear(list);
  items.forEach(function (item) {
    const row = RF.el("li", undefined, "list-item");
    row.appendChild(RF.el("span", item.content));
    row.appendChild(RF.el("span", item.kind + " · " + RF.formatTime(item.created_at), "meta"));
    // delete button -> RF.del -> load()
  });
}
```

### 5.3 行为细节

- 表单提交后清空输入并刷新列表；失败用 `RF.toast(..., "error")`。
- 检索使用 `encodeURIComponent`，结果单独渲染，不覆盖列表。
- 删除按钮在行尾，成功后刷新列表并提示。
- 所有用户内容经 `textContent`，不拼接 HTML。

### 5.4 Checklist

- [ ] 1. 路由与导航。
- [ ] 2. 模板与脚本。
- [ ] 3. E2E 用例。
- [ ] 4. 文档与状态。
- [ ] 5. 本机与 CI 验证。
- [ ] 6. PR 合并。

---

## 6. 验证方式

| 项 | 命令 / 操作 | 期望 |
| --- | --- | --- |
| e2e | `uv run pytest -m e2e tests/e2e -q` | 5 passed |
| 默认套件 | `uv run pytest -q` | 不含 e2e，仍全绿 |
| 静态 | `ruff check` / `format --check` | 通过 |
| CI | PR 的 `lint` / `test` / `image` / `e2e` | 全部 success |

---

## 7. 风险与回滚

| 风险 | 缓解 |
| --- | --- |
| 记忆内容含 HTML | 全部 `textContent`，无 `innerHTML` |
| 列表过大 | 上限 100；检索另走 search |
| 删除误触 | 单用户本地台，保持轻量；后续可加确认 |
| 回滚 | 删除路由/模板/脚本与导航项，API 不受影响 |

---

## 8. Execute Log

| # | 动作 | 结果 |
| --- | --- | --- |
| 1 | 路由与导航 | `PAGES` 增加 `memory`（「长期记忆」）；`layout.html` 导航加入入口 |
| 2 | 模板 | `templates/memory.html`：新增表单（内容+类型）、检索、列表 |
| 3 | 脚本 | `views/memory.js`：列表/新增/检索/删除，全部 `textContent` |
| 4 | E2E | `PAGES` 加入 `/memory`；新增「新增→检索→删除」用例 |
| 5 | 回归 | `tests/integration/test_pages.py` 的 `PAGES` 参数化自动覆盖新页（+1 用例） |
| 6 | 文档 | 07 §7.3/§7.4、09 §8/§12、AGENTS/CLAUDE |
| 7 | PR | 分支 `feat/m29-memory-console` → PR #11 → 四个 job → squash 合并 |

## 9. Verification Evidence

| 项 | 命令 / 操作 | 结果 |
| --- | --- | --- |
| e2e | `pytest -m e2e tests/e2e -q` | `5 passed in 10.45s` |
| 默认套件 | `pytest -q` | `465 passed, 1 skipped, 5 deselected in 206.69s`（page 参数化 +1） |
| 静态检查 | `uv run ruff check .` / `format --check .` | 通过 |
| CI | run `47608920569`（PR #11） | `lint` / `image` success；`test` `466 passed, 5 deselected`；`e2e` `5 passed in 9.36s` |

## 10. Plan-Execution Diff

| 项 | 计划 | 实际 | 原因 |
| --- | --- | --- | --- |
| 后端改动 | 计划零改动 | 零改动 | API 已具备四个操作 |
| 默认套件数量 | 计划不变 | +1（465） | `test_pages.py` 参数化遍历 `PAGES` |
| 文档编号 | 计划在 07 增小节 | 原「页面结构」7.3 顺延为 7.4 | 避免重号 |
| 用例数 | 计划 5 条 | 5 条 | 与计划一致 |

## 11. Review Verdict

| 轴 | 检查项 | 结论 | 证据 |
| --- | --- | --- | --- |
| Axis-1 | 目标与验收 | PASS | §1（6 条） |
| Axis-1 | 逐条验证 | PASS | §9（4 项） |
| Axis-2 | Checklist | PASS | §5.4 |
| Axis-2 | 偏差 | PASS | §10（4 项） |
| Axis-3 | 安全 | PASS | 全部 `textContent`；删除走鉴权 API；无新端点 |
| Axis-3 | 正确性 | PASS | E2E 覆盖增删查；页面参数化测试覆盖渲染 |
| Axis-3 | 可维护性 | PASS | 复用 `RF` 与既有页面结构 |
| Axis-3 | 未覆盖项 | PARTIAL | 语义召回、批量导入导出 |

**Overall Verdict：PASS**。长期记忆从「只能调 API」变成可用的管理台页面，并被默认套件与 E2E 同时覆盖。

## 12. Gate

- 当前 `Review`，等待用户验收；PR #11 四个检查通过后 squash 合并。
- 下一阶段候选：PDF 导出、视觉回归、跨主机压测。
