# Reportify M25 · 报告回滚 — Spec

> 层级：Feature Spec（报告产品能力）
> 依据：`AGENTS.md` §8、`docs/architecture/08-data-model.md` §6.18、`06-report-engine.md`（版本链）、
> `src/reportify/modules/reports/service.py`（M7/M9）。
> 前置：M0–M24 已实现。报告已有版本链、结构化 diff 与下载，但只能追加新版本；操作者无法把某一版
> 重新发布为当前版本。

---

## 0. 状态

| 字段 | 值 |
| --- | --- |
| Phase | `Review` |
| Status | `IMPLEMENTED`（等待用户验收） |
| Approval | 目标轮次指令（2026-12-06，round 2） |
| 任务单元 | `rollback` 服务方法、API、版本链标注、管理台入口、测试与文档 |
| 不包含 | 删除历史版本、回滚同时回滚数据快照、跨 Task 回滚、报告对比区块 |

**Done Contract**：`POST /api/v1/reports/{id}/rollback {"version": N}` 把第 N 版的内容发布为新的当前版本
（版本号 +1、`parent` 指向原当前版本、字节与 `content_hash` 与原版本一致），旧版本文件保持不变；
版本链能看出「回滚自 vN」。

---

## 1. 目标与验收

1. `ReportService.rollback(report_id, version=)`：
   - 在同一个 Task 的版本链中定位目标版本；
   - 复制目标版本的 HTML 文件为新 `report_id` 的文件，`content_hash` 与目标一致；
   - 新版本 `version = 当前版本 + 1`、`parent_report_id = 原当前版本`、`run_id` 取目标版本的来源 run；
   - 在 `lineage.rollback` 记录 `source_report_id` / `source_version` / `restored_by`；
   - 把 `analysis_task.report_ref_id` 指向新版本。
2. `POST /api/v1/reports/{report_id}/rollback`，请求体 `{"version": int ≥1}`：
   - 目标版本不存在 → 404；目标就是当前版本 → 409。
3. `GET /reports/{id}/revisions` 每项增加 `rolled_back_from`（无回滚为 `null`）。
4. 回滚写入一条通知（复用 `report_generated` kind，标题「报告已回滚：…」）。
5. 管理台「版本与对比」卡片增加版本号输入与「回滚到该版本」按钮，版本链标注回滚来源。
6. `ruff`、全量 pytest 全绿；PR 三个 job 全绿后合并。

---

## 2. In / Out of Scope

**In**：回滚服务、API、schema 字段、通知、UI、测试与文档（08 §6.18 注记）。

**Out**：删除/压缩历史版本；回滚数据快照（快照不可变）；跨 Task 回滚；报告对比区块、PDF 导出；
回滚权限细分（沿用单用户鉴权）。

---

## 3. Research Findings

| 事实 | 结论 | 影响 |
| --- | --- | --- |
| `generate()` 从 schema 重新渲染并生成新 `report_id` | 回滚不能走 generate（会改 `generated_at`/lineage） | 直接复制目标文件字节 |
| `revisions()` 沿 `parent_report_id` 走链 | 可复用来定位目标版本 | 抽出 `_chain()` 复用 |
| `report_ref.storage_path` 只是文件名，`file_path()` 做目录逃逸校验 | 复制安全 | 读目标文件后用 `_write()` 写新文件 |
| `run_id` 是 NOT NULL | 回滚没有新 run | 取目标版本的 `run_id`（内容确实出自那次 run） |
| 通知 kind 有 CHECK 约束 | 新增 kind 需迁移 | 复用 `report_generated`，标题区分 |
| 版本链与 diff 已在 UI 展示 | 只需加入口 | 输入版本号 + 按钮 |

来源：`src/reportify/modules/reports/service.py`、`db/models/report.py`、`db/models/notification.py`、
`static/views/reports.js`。

---

## 4. Open Questions（默认决策）

| # | 问题 | 决策 |
| --- | --- | --- |
| Q1 | 回滚是「复制」还是「重渲染」 | 复制字节：保证与原版本完全一致，hash 可验证 |
| Q2 | 新版本的 `run_id` | 取目标版本的 run（内容来源） |
| Q3 | 回滚标记位置 | `lineage.rollback`（JSONB，无需迁移） |
| Q4 | 当前版本回滚 | 409，避免制造无意义的新版本 |
| Q5 | 通知 kind | 复用 `report_generated`，标题写「回滚」 |
| Q6 | UI 交互 | 版本号输入 + 按钮；结果 toast 后刷新列表 |

---

## 5. Plan（Contract）

### 5.1 File Changes

| 路径 | 动作 | 内容 |
| --- | --- | --- |
| `src/reportify/modules/reports/service.py` | 更新 | `_chain()` 抽取、`rollback()`、回滚通知 |
| `src/reportify/modules/reports/schemas.py` | 更新 | `ReportRollbackRequest`、`ReportRevisionRead.rolled_back_from` |
| `src/reportify/api/routes/reports.py` | 更新 | `POST /{report_id}/rollback` |
| `src/reportify/static/views/reports.js`、`templates/reports.html` | 更新 | 回滚入口与版本链标注 |
| `tests/integration/test_report_rollback.py` | 新增 | 4 条用例 |
| `docs/architecture/08-data-model.md`、`06-report-engine.md`、`07-api-and-ui.md`、`09-engineering.md` | 更新 | 字段注记、端点、进度 |
| `mydocs/specs/2026-12-06_11-35_Reportify-M25-Report-Rollback.md` | 新增 | 本文件 |

### 5.2 关键片段

```python
async def rollback(self, report_id: UUID, *, version: int) -> ReportRefView:
    async with self._session_factory() as session:
        head = await reports_repo.get_report(session, report_id)
        if head is None:
            raise NotFound(f"report not found: {report_id}")
        if head.version == version:
            raise Conflict("report is already at this version")
        chain = await self._chain(session, head)
        target = next((item for item in chain if item.version == version), None)
        if target is None:
            raise NotFound(f"version {version} is not part of this report chain")
        payload = self.file_path(target).read_bytes()
        new_id = uuid4()
        path = self._write(new_id, payload)
        lineage = dict(target.lineage or {})
        lineage["rollback"] = {
            "source_report_id": str(target.id),
            "source_version": target.version,
            "restored_by": head.version,
        }
        report = await reports_repo.create_report(...)
```

### 5.3 行为细节

- 复制不重渲染：`content_hash` 与目标版本逐字节一致，可作为回归断言。
- `parent_report_id` 指向回滚前的当前版本，链条保持线性；历史版本文件与记录都不改动。
- `analysis_task.report_ref_id` 指向新版本，列表与 diff 以新版本为当前。
- 通知失败不影响回滚（沿用 `_notify_generated` 的异常隔离）。

### 5.4 Checklist

- [ ] 1. 服务与 schema。
- [ ] 2. API 与错误语义。
- [ ] 3. UI。
- [ ] 4. 测试。
- [ ] 5. 文档。
- [ ] 6. 本机与 CI 验证。
- [ ] 7. PR 合并。

---

## 6. 验证方式

| 项 | 命令 / 操作 | 期望 |
| --- | --- | --- |
| 回滚成功 | `pytest tests/integration/test_report_rollback.py -q` | v3、hash 等于 v1、parent 为 v2 |
| 回滚当前版本 | 同上 | 409 |
| 未知版本 | 同上 | 404 |
| 版本链标注 | 同上 | v3 `rolled_back_from == 1` |
| 全量 | `uv run pytest -q` | 全绿 |
| 静态 | `ruff check` / `format --check` | 通过 |

---

## 7. 风险与回滚

| 风险 | 缓解 |
| --- | --- |
| 回滚放大存储 | 文件按版本保留；清理策略沿用 retention（报告文件不自动删，后续可加） |
| 回滚到跨 Task 版本 | 只在当前链内查找，找不到即 404 |
| 并发回滚 | 版本号取当前 head + 1；两个并发回滚之一会命中版本唯一性（后续可加锁） |
| 回滚误操作 | 只追加新版本，不删除历史；UI 需输入版本号 |
| 回滚实现回退 | 删除端点与服务方法，历史数据不受影响 |

---

## 8. Execute Log

| # | 动作 | 结果 |
| --- | --- | --- |
| 1 | 服务 | `_chain()` 从 `revisions()` 抽出复用；`rollback()` 复制目标版本字节、生成新 `report_id`、写 `lineage.rollback` |
| 2 | 通知 | 复用 `report_generated`，标题「报告已回滚：…」，payload 含 `rolled_back_from` |
| 3 | API | `POST /api/v1/reports/{report_id}/rollback`，请求体 `{"version": N}` |
| 4 | Schema | `ReportRollbackRequest`；`ReportRevisionRead.rolled_back_from` |
| 5 | UI | 「版本与对比」卡片增加版本号输入与按钮；版本链标注「回滚自 vN」 |
| 6 | 测试 | `test_report_rollback.py` 4 条：成功、当前版本 409、未知版本 404、二次回滚 |
| 7 | 文档 | 08 §6.18、07 §5.5/§6、09 §12、架构 README、README、AGENTS/CLAUDE |
| 8 | 验证 | 回滚相关 6 passed；全量 454 passed + 1 skipped；ruff/format 通过 |
| 9 | PR | 分支 `feat/m25-report-rollback` → PR #7 → 三个 job → squash 合并 |

## 9. Verification Evidence

| 项 | 命令 / 操作 | 结果 |
| --- | --- | --- |
| 回滚用例 | `pytest tests/integration/test_report_rollback.py tests/integration/test_report_revisions.py -q` | `6 passed in 28.67s` |
| 内容一致 | 回滚响应 vs 目标版本 | `content_hash` 相等、`version=3`、`parent_report_id` 指向 v2 |
| 版本链 | `GET /reports/{id}/revisions` | `[1, 2, 3]`，`rolled_back_from = [null, null, 1]` |
| 对比 | `GET /reports/{id}/diff` | base v2 → target v3，`sections_removed=["trend"]`，KPI 25→20 |
| 历史保留 | 两次 `download` | v1 与 v3 均 200 |
| 通知 | `GET /notifications?limit=100` | 存在 `report_id` 匹配且标题含「回滚」 |
| 静态检查 | `uv run ruff check .` / `format --check .` | 通过 |
| 全量（本机） | `pytest -q`（真实 PG/Redis） | `454 passed, 1 skipped in 247.63s` |
| CI | run `47603996538`（PR #7） | `lint` / `image` success；`test` `455 passed, 2 warnings in 99.51s` |

## 10. Plan-Execution Diff

| 项 | 计划 | 实际 | 原因 |
| --- | --- | --- | --- |
| 数据库变更 | 计划不加列 | 一致（`lineage.rollback`） | 避免为审计标记加迁移 |
| 通知 kind | 计划复用 `report_generated` | 一致 | 通知 kind 有 CHECK 约束 |
| 版本链辅助 | 计划抽 `_chain()` | 一致 | `revisions` 与 `rollback` 共用 |
| 测试条数 | 计划 4 条 | 4 条 | 与计划一致 |

## 11. Review Verdict

| 轴 | 检查项 | 结论 | 证据 |
| --- | --- | --- | --- |
| Axis-1 | 目标与验收 | PASS | §1（6 条） |
| Axis-1 | 逐条验证 | PASS | §9（9 项） |
| Axis-2 | Checklist | PASS | §5.4 |
| Axis-2 | 偏差 | PASS | §10（4 项） |
| Axis-3 | 安全 | PASS | 鉴权路由；文件读取仍走 `file_path()` 目录逃逸校验 |
| Axis-3 | 正确性 | PASS | hash 与目标版本一致；历史文件不动 |
| Axis-3 | 可维护性 | PASS | 复制逻辑集中在 `rollback()`，链遍历复用 `_chain()` |
| Axis-3 | 未覆盖项 | PARTIAL | 并发回滚串行化、历史版本清理 |

**Overall Verdict：PASS**。报告从「只能追加」变为「可把任一历史版本重新发布为当前版本」，并保留可核对的版本链。

## 12. Gate

- 当前 `Review`，等待用户验收；PR #7 三个检查通过后 squash 合并。
- 下一阶段候选：跨机器多 worker 压测、浏览器 E2E。
