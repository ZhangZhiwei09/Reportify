# Reportify M28 · 浏览器 E2E 冒烟 — Spec

> 层级：Chore Spec（前端质量门）
> 依据：`AGENTS.md` §8（API/UI 验证）、`docs/architecture/07-api-and-ui.md`、`static/views/*.js`、`templates/*.html`。
> 前置：M0–M27 已实现。管理台 8 个页面与前端脚本没有任何自动化验证，`07 §5.6` 的「浏览器 E2E」一直是空缺。

---

## 0. 状态

| 字段 | 值 |
| --- | --- |
| Phase | `Review` |
| Status | `IMPLEMENTED`（等待用户验收） |
| Approval | 目标轮次指令（2026-12-06，round 5） |
| 任务单元 | Playwright 依赖与 E2E 夹具、4 条冒烟用例、CI e2e job、文档 |
| 不包含 | 视觉回归截图、移动端、跨浏览器（只跑 Chromium）、报告下载内容比对、压测 |

**Done Contract**：`pytest -m e2e tests/e2e` 在真实 uvicorn + Chromium 上跑通：8 个页面无 JS 错误，
新建会话→发送消息→收到回复，MCP Server 表单创建后出现在列表，报告页表头存在；CI 有独立 e2e job。

---

## 1. 目标与验收

1. dev 依赖加入 Playwright；`uv run playwright install chromium` 可用。
2. `tests/e2e/app_server.py`：用脚本模型启动真实 uvicorn（端口、DB、reports 目录由环境变量传入）。
3. `tests/e2e/conftest.py`：迁移+清库、启动/关闭服务、Chromium、页面与控制台错误收集。
4. 用例（`@pytest.mark.e2e`）：
   - 8 个页面渲染且无 `pageerror`；
   - `/analysis` 新建会话 → 发送 → `完成。` 出现在消息区；
   - `/mcp` 表单创建 Server → 列表出现；
   - `/reports` 表头渲染。
5. 默认 `pytest` 排除 e2e（`addopts` 带 `-m "not e2e"`），`pytest -m e2e` 显式运行。
6. CI 新增 `e2e` job（PostgreSQL/Redis services + `playwright install --with-deps chromium`）。
7. `ruff`、全量 pytest 全绿；PR 四个 job 全绿后合并。

---

## 2. In / Out of Scope

**In**：Playwright 依赖、E2E 夹具与 4 条用例、pytest marker、CI job、契约测试、文档。

**Out**：截图视觉回归、Firefox/WebKit、移动端、真实 LLM、审批/取消的浏览器交互、PDF 导出。

---

## 3. Research Findings

| 事实 | 结论 | 影响 |
| --- | --- | --- |
| 管理台页面：`/`、`/analysis`、`/reports`、`/scheduler`、`/sources`、`/metadata`、`/mcp`、`/skills`、`/templates` | 页面路由齐全 | 冒烟可覆盖全部 |
| `#new-conversation` 建会话后直接设置 `state.conversationId` | 无需先点列表 | 用例更短 |
| `RF.toast` 写入 `#app-toast` | 断言 toast 可行 | MCP 建服可校验列表 |
| 应用在无 `auth_token` 时不鉴权 | E2E 不需 token | 夹具简单 |
| 运行需要模型；`create_app(model=...)` 支持注入 | 启动器可用 `scripted_model([])` | 不调用真实 LLM |
| CI 已有 PostgreSQL/Redis service 模式 | e2e job 可复用 | 无需新基础设施 |

来源：`api/routes/pages.py`、`static/views/analysis.js`、`templates/*.html`、`.github/workflows/ci.yml`（2026-12-06）。

---

## 4. Open Questions（默认决策）

| # | 问题 | 决策 |
| --- | --- | --- |
| Q1 | 浏览器 | 只跑 Chromium（Playwright 自带） |
| Q2 | 是否需要登录 | 不需要：E2E 环境不设 `auth_token` |
| Q3 | 默认是否跑 e2e | 否；`addopts` 排除，CI 单独 job |
| Q4 | 数据准备 | 会话开始前迁移 + TRUNCATE |
| Q5 | 服务生命周期 | session 级子进程，健康检查后使用，结束 terminate |
| Q6 | 失败诊断 | 收集 `pageerror`；失败时 pytest 输出页面 URL |

---

## 5. Plan（Contract）

### 5.1 File Changes

| 路径 | 动作 | 内容 |
| --- | --- | --- |
| `pyproject.toml` | 更新 | dev 依赖 `playwright`；`markers`；`addopts` 排除 e2e |
| `tests/e2e/__init__.py` | 新增 | 包标记 |
| `tests/e2e/app_server.py` | 新增 | 注入脚本模型的 uvicorn 启动器 |
| `tests/e2e/conftest.py` | 新增 | 数据库、服务、浏览器夹具 |
| `tests/e2e/test_console_smoke.py` | 新增 | 4 条 e2e 用例 |
| `.github/workflows/ci.yml` | 更新 | `e2e` job |
| `tests/unit/test_ci_workflow.py` | 更新 | job 集合与 e2e 步骤断言 |
| `docs/architecture/07-api-and-ui.md`、`09-engineering.md`、`README.md`、`AGENTS.md`/`CLAUDE.md` | 更新 | 验证方式与状态 |
| `mydocs/specs/2026-12-06_12-30_Reportify-M28-Browser-E2E.md` | 新增 | 本文件 |

### 5.2 关键片段

```python
@pytest.fixture
def console(browser, live_server):
    context = browser.new_context(base_url=live_server)
    page = context.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    yield SimpleNamespace(page=page, errors=errors)
    context.close()
```

### 5.3 行为细节

- 启动器读取 `E2E_PORT` / `E2E_DATABASE_URL` / `E2E_REPORTS_DIR`，不污染开发库。
- 健康检查轮询 `/api/v1/health`，30s 未就绪即失败并打印进程退出码。
- e2e job 与 test job 相同 service 配置；`uv run playwright install --with-deps chromium` 安装浏览器与系统依赖。
- 默认 `addopts` 追加 `-m "not e2e"`；e2e job 用 `-m e2e` 覆盖。

### 5.4 Checklist

- [ ] 1. 依赖与启动器。
- [ ] 2. 夹具与用例。
- [ ] 3. CI e2e job 与契约。
- [ ] 4. 文档与状态。
- [ ] 5. 本机与 CI 验证。
- [ ] 6. PR 合并。

---

## 6. 验证方式

| 项 | 命令 / 操作 | 期望 |
| --- | --- | --- |
| e2e | `uv run pytest -m e2e tests/e2e -q` | 4 passed |
| 默认套件 | `uv run pytest -q` | 不含 e2e，仍全绿 |
| 契约 | `pytest tests/unit/test_ci_workflow.py -q` | 通过 |
| 静态 | `ruff check` / `format --check` | 通过 |
| CI | PR 的 `lint` / `test` / `image` / `e2e` | 全部 success |

---

## 7. 风险与回滚

| 风险 | 缓解 |
| --- | --- |
| CI 浏览器依赖缺失 | `--with-deps chromium`；job 独立，失败不影响其他 job 结论 |
| E2E flaky | 显式等待元素/文本，超时 20s；不用固定 sleep |
| 端口冲突 | 动态空闲端口 |
| 数据污染 | 独立 TRUNCATE + 子进程使用测试库 |
| 回滚 | 移除 e2e 目录、job 与依赖；不影响主套件 |

---

## 8. Execute Log

| # | 动作 | 结果 |
| --- | --- | --- |
| 1 | 依赖 | dev 依赖加入 `playwright 1.65.3`；本机 Chromium 安装并实测可启动 |
| 2 | 启动器 | `tests/e2e/app_server.py` 用 `scripted_model([])` 起真实 uvicorn（`E2E_PORT`/`E2E_DATABASE_URL`/`E2E_REPORTS_DIR`） |
| 3 | 夹具 | 迁移 + TRUNCATE（在独立线程跑 alembic，避开 pytest-asyncio 的 loop）、健康检查、Chromium、`pageerror` 收集 |
| 4 | 用例 | 8 页面渲染无 JS 错误；会话→发送→回复；MCP 建服入列表；报告表头 |
| 5 | pytest | 新增 `e2e` marker；`addopts` 追加 `-m 'not e2e'`，`-m e2e` 显式覆盖 |
| 6 | CI | 新增 `e2e` job（PostgreSQL/Redis services + `playwright install --with-deps chromium` + `pytest -m e2e tests/e2e`） |
| 7 | 契约 | `test_ci_workflow.py` 断言四个 job 与 e2e 步骤（13 passed） |
| 8 | 文档 | 09 §8/§12、README、AGENTS/CLAUDE |
| 9 | PR | 分支 `feat/m28-browser-e2e` → PR #10 → 四个 job → squash 合并 |

## 9. Verification Evidence

| 项 | 命令 / 操作 | 结果 |
| --- | --- | --- |
| Chromium | `playwright install chromium` + 启动脚本 | `browser_ok ok` |
| e2e | `pytest -m e2e tests/e2e -q` | `4 passed in 11.26s`（首次 14.28s） |
| 默认套件 | `pytest -q` | `464 passed, 1 skipped, 4 deselected in 234.77s` |
| 契约 | `pytest tests/unit/test_ci_workflow.py -q` | `13 passed` |
| 静态检查 | `uv run ruff check .` / `format --check .` | 通过 |
| CI | run `47607862928`（PR #10） | `lint` / `image` / `test`（`465 passed, 4 deselected`）/ `e2e`（`4 passed in 9.40s`）全部 success |

## 10. Plan-Execution Diff

| 项 | 计划 | 实际 | 原因 |
| --- | --- | --- | --- |
| Alembic 初始化 | 计划直接 `command.upgrade` | 放进 `ThreadPoolExecutor` 线程 | pytest-asyncio 已在本线程跑 loop，`asyncio.run` 会冲突 |
| 环境变量 | 计划只用 E2E_* | 额外临时设置 `REPORTIFY_DATABASE_URL` / `REPORTIFY_SECRET_KEY` | alembic `env.py` 通过 Settings 读环境 |
| 用例数 | 计划 4 条 | 4 条 | 与计划一致 |
| 页面数 | 计划「8 个页面」 | 实际 9 个路径（`/` + 8 个功能页） | 与 App 路由一致 |

## 11. Review Verdict

| 轴 | 检查项 | 结论 | 证据 |
| --- | --- | --- | --- |
| Axis-1 | 目标与验收 | PASS | §1（7 条） |
| Axis-1 | 逐条验证 | PASS | §9（6 项） |
| Axis-2 | Checklist | PASS | §5.4 |
| Axis-2 | 偏差 | PASS | §10（4 项） |
| Axis-3 | 安全 | PASS | 测试库、临时 reports 目录、无鉴权环境、不调用真实 LLM |
| Axis-3 | 正确性 | PASS | 页面无 `pageerror`；会话收到真实回复；MCP 建服入列 |
| Axis-3 | 可维护性 | PASS | 夹具集中；默认套件不含浏览器依赖 |
| Axis-3 | 未覆盖项 | PARTIAL | 视觉回归、跨浏览器、移动端 |

**Overall Verdict：PASS**。管理台从「零自动化」变为「真实 Chromium + 真实服务」的可重复冒烟，
CI 多了一个独立 job，主套件仍保持无浏览器依赖。

## 12. Gate

- 当前 `Review`，等待用户验收；PR #10 四个检查通过后 squash 合并。
- 下一阶段候选：PDF 导出、视觉回归、跨主机压测。
