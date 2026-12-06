# Reportify M41 · 移动端适配 / 功能级 CodeMap / 依赖升级策略 — Spec

> 层级：Feature Spec（UI 响应式 + 文档资产 + 依赖策略）
> 依据：`mydocs/backlog.md` B13、B15；`07-api-and-ui.md` §7；dependabot 开出的 #17/#18。
> 前置：控制台的 E2E 只覆盖 1280/1024 两个桌面视口；`mydocs/codemap/` 只有项目总图；
> dependabot 配置没有任何 ignore，两个 major 升级 PR（Python 基础镜像、pytest 9）被直接开出。

---

## 0. 状态

| 字段 | 值 |
| --- | --- |
| Phase | `Review` |
| Status | `IMPLEMENTED`（等待用户验收） |
| Approval | 用户 2026-12-06「一次性全部完成」 |
| 任务单元 | 手机视口布局（B13）、MCP OAuth 功能级 CodeMap（B15）、dependabot major 升级策略 |
| 不包含 | 平板/横屏、触控手势、像素基线；剩余两个功能级 CodeMap（报告版本链、上下文装配） |

**Done Contract**：390px 与 360px 下 10 个页面无横向滚动、导航 10 项可用、无 JS 错误；
`mydocs/codemap/` 有 MCP OAuth 的从入口到效果的地形图；dependabot 不再开 Python 基础镜像与
pytest 的 major 升级；B13/B15 从台账删除。

---

## 1. 目标与验收

1. **B13 手机布局**：`@media (max-width: 720px)` 把侧栏变成横向导航条、卡片成为独立横向滚动容器；
   E2E 新增 390×844 与 360×780 两个视口，逐页断言：导航 10 项、标题非空、无横向页面滚动、
   `.sidebar` 的 `flex-direction` 是 `row`、无 `pageerror`。
2. **B15 功能级 CodeMap**：`mydocs/codemap/2026-12-06_18-40_MCP-OAuth功能.md`——
   入口 / 主流程 / 分支 / 数据依赖 / 效果 / 相关能力 / 风险 / 验证 八个 Node + 4 张索引表，
   每个断言指到具体符号，并标注 `confirmed` / `unknown`。
3. **依赖策略**：dependabot 忽略 `python` 基础镜像的 major 升级与 `pytest` 的 major 升级；
   关闭 #17（`python:3.12-slim` → `3.15-slim`）与 #18（`pytest 8.4.2` → `9.2.0`），
   在 PR 上留下理由。
4. 项目 CodeMap 的 `Feature CodeMap Backlog` 节点更新为「MCP OAuth 已建图 + 剩余两项」；
   风险区把「只有桌面视口」改成「桌面 + 手机」。
5. 09 §8 的端到端行注明手机视口；台账删除 B13/B15。
6. `ruff` / 全量 `pytest` / `pytest -m e2e` 全绿；PR 四个 job 全绿后合并。

---

## 2. In / Out of Scope

**In**：响应式 CSS、手机 E2E、MCP OAuth CodeMap、dependabot ignore 与两个 PR 的处置、文档台账。

**Out**：平板与横屏断点；触控手势与移动端专属交互；像素级视觉基线；
其余两个功能级 CodeMap（项目图里保留为按需深潜）；真实升级 pytest 9 / Python 3.15。

---

## 3. 现状（Research）

| 事实 | 证据 |
| --- | --- |
| 侧栏固定 220px，`flex-shrink: 0`，窄屏下挤压内容 | `static/app.css` `.sidebar` |
| 只有一条 `max-width: 1000px` 的断点（只处理 `.grid.two`） | `app.css:78` |
| E2E 只参数化 `(1280,800)` 与 `(1024,768)` | `tests/e2e/test_layout.py:30` |
| 宽表会把页面撑出横向滚动 | `.card` 没有 `overflow-x` |
| `mydocs/codemap/` 只有项目总图 | 目录 |
| dependabot 无 `ignore`，已开出 #17/#18 | `.github/dependabot.yml`；PR 列表 |
| 项目基线锁 Python 3.12 与 `pytest<9` | `pyproject.toml`、`ci.yml` |

---

## 4. 方案

### 4.1 手机布局（CSS only）

```css
@media (max-width: 720px) {
  .shell { flex-direction: column; }
  .sidebar { width: 100%; flex-direction: row; overflow-x: auto; }
  .nav { flex-direction: row; }
  .sidebar-foot { display: none; }
  .card { overflow-x: auto; }   /* 宽表在自己卡片里滚动，不撑宽页面 */
}
```

- 不引入 JS 抽屉：控制台只有 10 个页面，横向条比汉堡菜单更少状态。
- `.card` 作为滚动容器而不是给 `table` 改 `display`：后者会破坏表格布局算法。
- 断点 720px：低于这个宽度 220px 侧栏占比过大。

### 4.2 手机 E2E

沿用桌面用例的结构（同一组 `PAGES`、同样的横向滚动断言），新增两条：
`flex-direction === "row"` 与 `pageerror` 为空。视口取 `(390,844)` 与 `(360,780)`。

### 4.3 功能级 CodeMap

按 codemap 技能的 feature 模板；内容边界：只写「改哪里、牵动谁、怎么验」，不复述 `03 §7–§8`。
风险节点必须写**可验证**的原因（例如「回调无鉴权靠签名 state + cookie 双校验」要指到测试）。

### 4.4 依赖升级策略

- `ignore: dependency-name: python, semver-major`（docker）：基础镜像大版本等于平台迁移，
  要配套改 `pyproject` 与 CI，不该由 dependabot 自动开 PR。
- `ignore: dependency-name: pytest, semver-major`（uv）：项目锁 `pytest>=8,<9`，升级要单独一轮验证。
- 关掉 #17/#18，在 PR 上写明理由与触发条件。

---

## 5. Plan

| # | 步骤 | 产出 | 检查点 |
| --- | --- | --- | --- |
| 1 | 落盘本 Spec | 本文件 | 用户已批准批量执行 |
| 2 | CSS 手机断点 | `app.css` | 桌面用例不回归 |
| 3 | 手机 E2E 两条 | `test_layout.py` | 本地 5 passed |
| 4 | MCP OAuth CodeMap | `mydocs/codemap/…MCP-OAuth功能.md` | 八个 Node + 四张表 |
| 5 | dependabot ignore + 关 #17/#18 | 配置与 PR 状态 | 配置测试仍绿 |
| 6 | 文档台账 | 09、项目 CodeMap、backlog | 契约测试 |
| 7 | 全量验证 + PR + 四 job | 合并 | CI 全绿 |

### 5.4 Checklist

- [ ] 390/360 两视口 10 页无横向滚动
- [ ] 手机下导航 10 项仍可点
- [ ] 桌面用例没有回归
- [ ] CodeMap 每节都有 Evidence 与 Next Drill-Down
- [ ] dependabot 配置测试仍绿
- [ ] #17/#18 已关闭并写明理由
- [ ] B13/B15 已从 backlog 删除

---

## 6. 验证方式

| 项 | 命令 | 期望 |
| --- | --- | --- |
| 静态 | `uv run ruff check .` / `uv run ruff format --check .` | 通过 |
| 布局 E2E | `uv run pytest -m e2e tests/e2e/test_layout.py -q` | 5 passed（含 2 个手机视口） |
| 全量 E2E | `uv run pytest -m e2e tests/e2e -q` | 12 passed |
| 全量 | `uv run pytest -q` | 563 passed + 1 skipped |
| CI | PR 四个 job | 全 success |

---

## 7. 风险与回滚

| 风险 | 缓解 |
| --- | --- |
| 手机断点影响桌面样式 | 断点只在 `max-width: 720px` 内生效；桌面 E2E 原样保留 |
| 卡片横向滚动掩盖布局错误 | 页面级横向滚动仍被断言为 0 |
| dependabot ignore 过宽 | 只 ignore `python` 与 `pytest` 的 major，minor/patch 照常提 |
| CodeMap 与代码漂移 | 头部声明「不是真相源」，风险节点带验证入口 |
| 回滚 | 纯 CSS + 文档 + 配置；revert 即回退 |

---

## 8. Execute Log

| # | 动作 | 结果 |
| --- | --- | --- |
| 1 | 分支 `feat/m41-mobile-and-codemap` | 基于 `be969c6`（M40 合并点） |
| 2 | 手机断点 | `app.css` 新增 `max-width: 720px` 块：横向导航 + 卡片自带横向滚动 |
| 3 | 手机 E2E | `test_layout.py` 加 390×844 / 360×780 两个视口，逐页 10 个 |
| 4 | MCP OAuth CodeMap | 8 个 Node + 4 张索引表，风险节点带验证入口 |
| 5 | dependabot | `python`/`pytest` 的 major 加 `ignore`；关闭 #17/#18 并写明理由 |
| 6 | 文档台账 | 09 §8、项目 CodeMap（能力表/风险区/深潜 backlog）、backlog 删除 B13/B15 |
| 7 | 全量验证 + PR + 四 job | 见 §9 |

## 9. Verification Evidence

| 项 | 命令 / 操作 | 结果 |
| --- | --- | --- |
| 静态检查 | `uv run ruff check .` / `uv run ruff format --check .` | `All checks passed!` / `314 files already formatted` |
| 布局 E2E | `uv run pytest -m e2e tests/e2e/test_layout.py -q` | **5 passed**（2 桌面 + 1 卡片越界 + 2 手机视口） |
| 全量 E2E | `uv run pytest -m e2e tests/e2e -q` | **12 passed in 17.13s** |
| 全量套件 | `uv run pytest -q` | `563 passed, 1 skipped, 12 deselected in 211.19s` |
| 配置契约 | `uv run pytest tests/unit/test_dependabot.py tests/unit/test_architecture_docs.py -q` | 10 passed（ignore 规则未破坏既有断言） |
| dependabot | 关闭 #17 / #18 | 两个 PR 均为 `closed` |
| CI | PR #25 | 四个 job 全 success；`test`：`564 passed, 12 deselected in 165.90s`；`e2e`：`12 passed in 12.31s` |

## 10. Plan-Execution Diff

| 项 | 计划 | 实际 | 原因 |
| --- | --- | --- | --- |
| 手机断言 | 计划三条（导航/标题/无滚动） | 四条：加 `flex-direction === "row"` | 只看「无横向滚动」无法证明侧栏真的变形；桌面布局在窄屏也可能不滚动但挤压内容 |
| 卡片滚动 | 计划给 `.card` 加 `overflow-x` | 同计划 | 比给 `table` 改 `display` 安全：后者会破坏表格布局算法 |
| 功能级 CodeMap | B15 原列三项候选 | 只做 MCP OAuth 一项 | 这是唯一 800+ 行、三条授权路径交织的能力；另两项继续放在项目图的深潜 backlog 里按需做 |
| 依赖升级 | 计划只加 ignore | 另关闭 #17/#18 并留言 | 只加 ignore 不会让已开的 PR 消失，会一直挂在待办里 |

## 11. Review Verdict

| 轴 | 检查项 | 结论 | 证据 |
| --- | --- | --- | --- |
| Axis-1 | 目标与验收（6 条） | PASS | §1 逐条对应 §9 |
| Axis-1 | 逐条验证 | PASS | 5 条布局 E2E + 12 条全量 E2E + 563 全量 |
| Axis-2 | Checklist（§5.4） | PASS | 7 项全勾 |
| Axis-2 | 偏差 | PASS | §10 四条，含一条范围收窄（CodeMap 只做最高价值项） |
| Axis-3 | 安全 | PASS | 纯 CSS/文档/配置；dependabot 只收窄 major，不放开任何权限 |
| Axis-3 | 正确性 | PASS | 手机视口真的切换了布局（断言 `flex-direction`），桌面用例未回归 |
| Axis-3 | 可维护性 | PASS | 断点集中在一处；CodeMap 每节点都有 Evidence 与 Next Drill-Down |
| Axis-3 | 未覆盖项 | PARTIAL | 平板/横屏、触控手势、像素基线——均声明 out of scope |

## 12. Gate

- 已合并：PR #25 → `0fd94f8`（squash）。四个 job 全 success。
- 台账：B13/B15 关闭。**剩余 4 项，全部由环境或外部触发条件阻塞**：
  B5（MCP 结果缓存，需自建代理层）、B8（多 Provider，等第二个供应商）、
  B12（跨主机压测，需多机）、B14（真实 MCP server 联调，需真实服务器）。
