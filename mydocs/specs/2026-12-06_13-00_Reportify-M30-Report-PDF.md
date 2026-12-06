# Reportify M30 · 报告 PDF 导出 — Spec

> 层级：Feature Spec（报告交付形态）
> 依据：`AGENTS.md` §6、`docs/architecture/07-api-and-ui.md` §5.5/§7.1、`09-engineering.md` §9、
> `modules/reports/{renderer,service}.py`、M28（Playwright 已进 dev 依赖）。
> 前置：M0–M29 已实现。报告只有单文件 HTML；需要 PDF 归档/转发的场景没有出口。

---

## 0. 状态

| 字段 | 值 |
| --- | --- |
| Phase | `Review` |
| Status | `IMPLEMENTED`（等待用户验收） |
| Approval | 目标轮次指令（2026-12-06，round 7） |
| 任务单元 | `pdf.py`（Chromium 渲染）、`GET /reports/{id}/pdf`、镜像内 Chromium、UI 下载入口、测试与文档 |
| 不包含 | 服务端字体嵌入调优、PDF 目录/水印、批量导出、无浏览器时的替代渲染（如 weasyprint） |

**Done Contract**：对已有报告调用 `GET /api/v1/reports/{id}/pdf` 返回有效 PDF（`%PDF` 头），
首次渲染后缓存复用；部署缺少 Chromium 时返回 503 `dependency_unavailable` 而不是 500；
运行镜像自带 Chromium，E2E 用真实浏览器渲染验证。

---

## 1. 目标与验收

1. `modules/reports/pdf.py`：
   - `render_pdf(html)` 用 Playwright headless Chromium 打印 A4、保留背景，等待 ECharts 绘制；
   - `html_to_pdf(html)` 在线程中执行，避免阻塞事件循环；
   - Playwright 缺失或浏览器启动失败 → `PdfUnavailable`。
2. `GET /api/v1/reports/{report_id}/pdf`：
   - 复用 `file_path()` 的目录逃逸校验；
   - 首次渲染写入 `{report_id}.pdf`，后续直接返回缓存；
   - `PdfUnavailable` → 503 `dependency_unavailable`（含安装提示）。
3. 运行镜像安装 Chromium（`PLAYWRIGHT_BROWSERS_PATH=/app/.playwright`，appuser 可读）。
4. 报告库行操作增加「PDF」链接。
5. 测试：单元 2 条（缺失/启动失败映射）、集成 2 条（渲染一次并缓存、503）、E2E 1 条（真实 Chromium）。
6. `ruff`、默认套件、e2e 全绿；PR 四个 job（含 image 构建）全绿后合并。

---

## 2. In / Out of Scope

**In**：渲染服务、PDF 端点、缓存、镜像安装、UI 入口、测试与文档。

**Out**：无浏览器部署的替代方案（weasyprint 等）；PDF 目录/页码/页眉水印；批量导出；
PDF 内容与 HTML 的逐像素一致性；对象存储。

---

## 3. Research Findings

| 事实 | 结论 | 影响 |
| --- | --- | --- |
| 报告是单文件 HTML，ECharts 内联且画在 canvas 上 | 纯 Python 渲染拿不到图表 | 必须用真实浏览器 |
| `playwright` 已在 dev 依赖（M28），Chromium 可安装 | 复用同一栈 | 运行时依赖 + 镜像安装 |
| `core/errors.py` 有 `DependencyUnavailable`（503） | 语义正合适 | 无需新增错误码 |
| `FileResponse` + `reports_dir` 校验已在下载端点使用 | 直接复用 | 安全路径一致 |
| 报告 HTML 内容哈希不可变（同一 `report_id` 只渲染一次） | PDF 可安全缓存 | 命中即返回 |
| e2e job 已安装 Chromium | 真实渲染测试放 e2e job | 测试 job 不装浏览器 |

来源：`modules/reports/renderer.py`、`api/routes/reports.py`、`core/errors.py`、`Dockerfile`、M28 Spec。

---

## 4. Open Questions（默认决策）

| # | 问题 | 决策 |
| --- | --- | --- |
| Q1 | 浏览器缺失时行为 | 503 `dependency_unavailable`，detail 提示安装命令 |
| Q2 | 缓存位置 | 与 HTML 同目录 `{report_id}.pdf` |
| Q3 | 页面参数 | A4、`print_background=True`、默认边距 |
| Q4 | 图表等待 | 固定 400ms 沉降（内联 ECharts 同页加载，无网络） |
| Q5 | 镜像体积 | 接受 +~450MB；在 09 §9 记录 |
| Q6 | 是否新增 UI 交互 | 只加「PDF」链接，新窗口下载 |

---

## 5. Plan（Contract）

### 5.1 File Changes

| 路径 | 动作 | 内容 |
| --- | --- | --- |
| `src/reportify/modules/reports/pdf.py` | 新增 | `PdfUnavailable`、`render_pdf`、`html_to_pdf` |
| `src/reportify/api/routes/reports.py` | 更新 | `GET /{report_id}/pdf`、缓存、503 映射 |
| `src/reportify/static/views/reports.js` | 更新 | 「PDF」链接 |
| `Dockerfile` | 更新 | 安装 Chromium + 系统依赖，`PLAYWRIGHT_BROWSERS_PATH` |
| `pyproject.toml` / `uv.lock` | 更新 | `playwright` 从 dev 依赖移到运行时依赖 |
| `tests/unit/test_report_pdf.py` | 新增 | 缺失/启动失败两条 |
| `tests/integration/test_report_pdf.py` | 新增 | 渲染一次并缓存、503 |
| `tests/e2e/test_report_pdf.py` | 新增 | 真实 Chromium 渲染报告 |
| `tests/unit/test_delivery.py` | 更新 | 镜像包含 Chromium |
| `docs/architecture/07-api-and-ui.md`、`09-engineering.md`、`README.md`、`AGENTS.md`/`CLAUDE.md` | 更新 | 端点、镜像、进度与状态 |
| `mydocs/specs/2026-12-06_13-00_Reportify-M30-Report-PDF.md` | 新增 | 本文件 |

### 5.2 关键片段

```python
def render_pdf(html: str) -> bytes:
    try:
        sync_playwright = _playwright_factory()
    except ImportError as exc:
        raise PdfUnavailable("playwright is not installed") from exc
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page()
        page.set_content(html, wait_until="load")
        page.wait_for_timeout(CHART_SETTLE_MS)
        return page.pdf(format="A4", print_background=True)
```

### 5.3 行为细节

- PDF 只在首次请求时生成；报告内容不可变，因此缓存无失效问题。
- 渲染在线程中执行，API 事件循环不被阻塞；同一时刻并发请求可能重复渲染，文件写入是幂等覆盖。
- `PdfUnavailable` 不写入 PDF 文件，后续请求可重试。
- 镜像内浏览器路径固定在 `/app/.playwright`，`chown` 给 appuser。

### 5.4 Checklist

- [ ] 1. 渲染模块。
- [ ] 2. 端点与缓存。
- [ ] 3. 镜像与依赖。
- [ ] 4. UI 入口。
- [ ] 5. 测试与文档。
- [ ] 6. 本机与 CI 验证。
- [ ] 7. PR 合并。

---

## 6. 验证方式

| 项 | 命令 / 操作 | 期望 |
| --- | --- | --- |
| 单元 | `pytest tests/unit/test_report_pdf.py -q` | 2 passed |
| 集成 | `pytest tests/integration/test_report_pdf.py -q` | 2 passed |
| 真实渲染 | `pytest -m e2e tests/e2e/test_report_pdf.py -q` | 1 passed，`%PDF` 头 |
| 全量 | `uv run pytest -q` | 全绿 |
| 镜像 | CI `image` job（`docker compose build`） | Chromium 安装成功，`/ready` 通过 |

---

## 7. 风险与回滚

| 风险 | 缓解 |
| --- | --- |
| 镜像体积 +~450MB | 记录在 09 §9；本地开发可不构建镜像 |
| Chromium 启动失败 | 映射 503 并给出安装提示，不写半成品文件 |
| 打印空白（图表未绘制） | 固定 400ms 沉降 + `print_background` |
| 并发重复渲染 | 幂等覆盖；后续可加锁 |
| 回滚 | 删除端点/模块与镜像安装，HTML 下载不受影响 |

---

## 8. Execute Log

| # | 动作 | 结果 |
| --- | --- | --- |
| 1 | 渲染模块 | `modules/reports/pdf.py`：`PdfUnavailable`、`render_pdf`（A4/保留背景/400ms 沉降）、`html_to_pdf`（线程） |
| 2 | 端点 | `GET /reports/{id}/pdf`：复用 `file_path()`；首次渲染写 `{id}.pdf`，命中缓存直接返回；`PdfUnavailable` → 503 |
| 3 | 依赖 | `playwright` 从 dev 依赖移到运行时依赖 |
| 4 | 镜像 | Dockerfile 安装 Chromium（`PLAYWRIGHT_BROWSERS_PATH=/app/.playwright`，chown appuser） |
| 5 | UI | 报告库行操作增加「PDF」链接 |
| 6 | 测试 | 单元 2、集成 2、E2E 1（真实 Chromium）；delivery 增加镜像断言 |
| 7 | CI 修复 | image job 首轮失败：slim 镜像缺 `libatomic1`（Playwright 的 node 驱动）→ 先装 `libatomic1 ca-certificates` |
| 8 | CI 修复 | test job 暴露 `test_approvals` 的时序竞态（状态先置 waiting、事件后发布）→ 用例改为等待 `approval_required` |
| 9 | 文档 | 07 §5.5/§7.1、09 §9/§12、README、AGENTS/CLAUDE |
| 10 | PR | 分支 `feat/m30-report-pdf` → PR #12 → 四个 job → squash 合并 |

## 9. Verification Evidence

| 项 | 命令 / 操作 | 结果 |
| --- | --- | --- |
| 单元 | `pytest tests/unit/test_report_pdf.py -q` | 2 passed |
| 集成 | `pytest tests/integration/test_report_pdf.py -q` | 2 passed（渲染一次并缓存、503 映射） |
| 真实渲染 | `pytest -m e2e tests/e2e -q` | `6 passed`，PDF 以 `%PDF` 开头、>5KB |
| 默认套件 | `pytest -q` | `470 passed, 1 skipped, 6 deselected` |
| 静态检查 | `uv run ruff check .` / `format --check .` | 通过 |
| CI | run `47610698949`（PR #12） | `lint` / `test`（`471 passed, 6 deselected`）/ `e2e`（`6 passed`）/ `image`（镜像含 Chromium，`/ready` 第 3 次通过）全部 success |

## 10. Plan-Execution Diff

| 项 | 计划 | 实际 | 原因 |
| --- | --- | --- | --- |
| E2E 调用方式 | 直接 `render_pdf` | 用 `ThreadPoolExecutor` 调用 | 会话级 Playwright 浏览器在本线程留下了运行中的 loop，同步 API 二次启动会报错 |
| 镜像依赖 | 计划只装 Chromium | 追加 `libatomic1`/`ca-certificates` | Playwright 的 node 驱动在 slim 镜像缺 `libatomic.so.1` |
| 审批用例 | 不在计划内 | 改为等待 `approval_required` 事件 | CI 暴露状态先于事件的时序竞态（产品行为正确） |
| 依赖位置 | 计划运行时依赖 | 一致 | 端点需要 `playwright` |
| 镜像体积 | 预计 +~450MB | 由 CI image job 实测（成功） | 本地不重建镜像 |
| 测试条数 | 计划 5 条（2+2+1） | 5 条 | 与计划一致 |

## 11. Review Verdict

| 轴 | 检查项 | 结论 | 证据 |
| --- | --- | --- | --- |
| Axis-1 | 目标与验收 | PASS | §1（6 条） |
| Axis-1 | 逐条验证 | PASS | §9（6 项） |
| Axis-2 | Checklist | PASS | §5.4 |
| Axis-2 | 偏差 | PASS | §10（4 项） |
| Axis-3 | 安全 | PASS | 路径校验复用；PDF 写入 `reports_dir`；无外网请求 |
| Axis-3 | 正确性 | PASS | 真实 Chromium 生成有效 PDF；缓存不重复渲染；缺浏览器 503 |
| Axis-3 | 可维护性 | PASS | 渲染模块独立、可单测；镜像安装集中在一层 |
| Axis-3 | 未覆盖项 | PARTIAL | 无浏览器替代方案、PDF 分页/水印、并发重复渲染 |

**Overall Verdict：PASS**。报告从「只有 HTML」补齐到「HTML + PDF」，且缺少浏览器时是明确的 503 而不是 500。

## 12. Gate

- 当前 `Review`，等待用户验收；PR #12 四个检查通过后 squash 合并。
- 下一阶段候选：视觉回归、跨主机压测。
