# Reportify M12 · Cleanup & Notifications — Spec

> 层级：Feature Spec（工程化收尾）
> 依据：`08-data-model.md` §9（保留策略与清理任务）、`09-engineering.md` §6（清理任务可先手动）、`07-api-and-ui.md` §5/§7。
> 前置：M0–M11 已实现（376 项测试通过）。`schedule` 表已能触发任务，但**没有任何清理任务，也没有任何通知渠道**。

---

## 0. 状态

| 字段 | 值 |
| --- | --- |
| Phase | `Review` |
| Status | `IMPLEMENTED`（等待用户验收） |
| Approval | 用户指令「先做第 2 项（清理 + 通知）」（2026-11-29） |
| 任务单元 | 保留策略清理（advisory lock + 进程内循环）、通知存储与 Webhook 投递、控制台未读提示 |
| 不包含 | 邮件/IM 多渠道、通知模板系统、清理压缩与归档到文件、按用户订阅 |

**Done Contract**：服务按保留天数清理事件/审计/快照/通知，多实例下不重复执行；运行失败、超时、
待审批、报告生成、定时派发失败都会产生通知；配置了 Webhook 时投递成功/失败均有记录且不影响主链路。

---

## 1. 目标与验收

1. `notification` 表与 `/api/v1/notifications` API：列表（`unread_only`）、未读数、标记已读、全部已读。
2. 通知来源：`run_failed`、`run_timed_out`、`approval_required`、`report_generated`、`schedule_skipped`、`schedule_failed`。
3. Webhook：`REPORTIFY_NOTIFY_WEBHOOK_URL`（SecretStr，不出现在 `/config`）配置后 POST JSON；
   URL 过 [SSRF 校验](src/reportify/core/ssrf.py)，超时 5s，失败只记 `delivery_error`，**绝不抛出**。
4. 清理：`run_event` 90d、`tool_call_audit` 180d、`workspace_audit` 90d、`dataset_snapshot` 90d 或 `expires_at` 过期、`notification` 30d。
5. 清理由进程内循环（默认每小时）+ 手动 `POST /api/v1/maintenance/run` 触发；用
   `pg_try_advisory_lock` 保证同一时刻只有一个实例在清理，拿不到锁直接跳过。
6. 控制台：`/static/notify.js` 在顶栏显示未读数，点击展开最近通知并可「全部已读」；CSP 保持 `script-src 'self'`。
7. `/config` 暴露 `features.notifications`、`features.maintenance`、`notifications.webhook_configured` 与保留天数。
8. `ruff`、`pytest` 全绿（含既有 376 项）。

---

## 2. In / Out of Scope

**In**：迁移 `0010`、`Notification` 模型、`modules/notifications/*`、`modules/maintenance/*`、运行时/报告/调度钩子、
`/notifications` 与 `/maintenance/run`、`notify.js`、配置、测试、文档回写。

**Out**：多渠道（邮件/企微/飞书）、重试队列、归档到冷存储、按用户/任务订阅、清理字节级压缩。

---

## 3. Research Findings

| 事实 | 结论 | 影响 |
| --- | --- | --- |
| 全局无 `expires_at`/`cleanup`/`retention` 代码 | 清理完全缺失 | 新增 `MaintenanceService` |
| `dataset_snapshot.expires_at` 字段已存在 | 清理可直接消费 | 无需改表 |
| 已有 `schedule` tick 循环可复用模式 | 清理也配进程内循环 | 与调度解耦，避免任务语义混用 |
| `ssrf.validate_url` 已是通用函数 | Webhook 复用同一策略 | 不新写校验 |
| `httpx` 已随 PydanticAI 依赖存在 | Webhook 不新增依赖 | 用 `httpx.AsyncClient` |

---

## 4. Open Questions（默认决策）

| # | 问题 | 决策 |
| --- | --- | --- |
| Q1 | 清理触发 | 进程内循环 + 手动端点；不用 ARQ（仍未启用） |
| Q2 | 多实例 | `pg_try_advisory_lock`，拿不到即跳过本轮 |
| Q3 | Webhook 失败 | 记录 `delivery_error`，不重试、不阻塞 |
| Q4 | 通知 UI | 顶栏未读徽标 + 面板，不新增页面（保持 8 视图） |
| Q5 | 保留期默认值 | 沿用 08 §9：事件 90、审计 180、workspace 90、快照 90、通知 30 |
| Q6 | 清理是否删除报告文件 | 不删；报告跟随 `report_ref`，由文件策略另行处理 |

---

## 5. Plan（Contract）

### 5.1 File Changes

| 路径 | 动作 | 内容 |
| --- | --- | --- |
| `src/reportify/db/migrations/versions/0010_notifications.py` | 新增 | `notification` 表与索引 |
| `src/reportify/db/models/notification.py` | 新增 | `Notification` 实体 |
| `src/reportify/modules/notifications/{__init__,schemas,service}.py` | 新增 | 写入、列表、已读、Webhook 投递 |
| `src/reportify/modules/maintenance/service.py` | 新增 | `run_once()` + 循环 + advisory lock |
| `src/reportify/modules/runtime/runtime.py` | 更新 | 失败/超时/待审批通知 |
| `src/reportify/modules/reports/service.py` | 更新 | 报告生成通知（可选注入） |
| `src/reportify/modules/scheduler/service.py` | 更新 | 派发 `skipped`/`failed` 通知 |
| `src/reportify/api/routes/{notifications,maintenance}.py` | 新增 | 通知 API 与手动清理 |
| `src/reportify/api/{app,deps}.py`、`routes/system.py` | 更新 | 装配、依赖、能力位 |
| `src/reportify/core/config.py` | 更新 | 清理与 Webhook 配置 |
| `src/reportify/static/notify.js`、`templates/layout.html` | 新增/更新 | 未读徽标与面板 |
| `tests/integration/{fake_webhook,test_notifications_api,test_maintenance}.py` | 新增 | 端到端 |
| `tests/unit/test_retention.py` | 新增 | 截止时间计算与保留期校验 |

### 5.2 关键签名

```python
class NotificationService:
    async def notify(
        self,
        *,
        kind: str,
        level: str,
        title: str,
        body: str = "",
        task_id: UUID | None = None,
        run_id: UUID | None = None,
        report_id: UUID | None = None,
        payload: dict[str, Any] | None = None,
    ) -> UUID: ...
    async def list(self, *, unread_only=False, limit=50, offset=0) -> list[NotificationRead]: ...
    async def unread_count(self) -> int: ...
    async def mark_read(self, notification_id: UUID) -> NotificationRead: ...
    async def mark_all_read(self) -> int: ...


class MaintenanceService:
    async def run_once(self, *, now: datetime | None = None) -> dict[str, int]: ...
    async def start(self) -> None: ...
    async def stop(self) -> None: ...
```

### 5.3 行为细节

- `notify()`：先落库并提交，再 best-effort 投递；投递成功写 `delivered_at`，失败写 `delivery_error[:500]`。
- 投递前 `validate_url(url, allow_loopback=settings.allow_loopback)`；SSRF 失败按投递失败记录。
- `run_once()`：`pg_try_advisory_lock(7412001)` → 按截止时间 `DELETE` → `pg_advisory_unlock` → 返回各表删除数；
  锁获取失败返回 `{"skipped": 1}`。异常时在 finally 释放锁。
- 截止时间：`now - timedelta(days=days)`；`dataset_snapshot` 额外删除 `expires_at < now`。
- 钩子全部 try/except 包裹，通知失败只记日志，不影响 run 结果。
- `notify.js`：轮询 `/notifications/unread-count`（30s），点击展开最近 10 条，`textContent` 渲染。

### 5.4 Checklist

- [x] 1. 迁移 + 模型 + 通知服务 + Webhook。
- [x] 2. 清理服务 + advisory lock + 循环 + 手动端点。
- [x] 3. 运行时/报告/调度钩子。
- [x] 4. 控制台未读徽标。
- [x] 5. 测试与全量回归。
- [x] 6. Reverse Sync：07/08/09 与 Spec。

---

## 6. 验证方式

| 项 | 命令 / 操作 | 期望 |
| --- | --- | --- |
| 静态检查 | `uv run ruff check .` | 通过 |
| 通知 API | `pytest tests/integration/test_notifications_api.py` | 列表/未读/已读/Webhook 投递 |
| 清理 | `pytest tests/integration/test_maintenance.py` | 旧行删除、新行保留、`expires_at` 生效 |
| 钩子 | 失败 run / 待审批 run | 对应通知落库 |
| 全量 | `uv run pytest -q` | 全绿 |

---

## 7. 风险与回滚

| 风险 | 缓解 |
| --- | --- |
| 清理误删活跃数据 | 只按时间/`expires_at`；默认值来自 08 §9；手动端点需显式调用 |
| Webhook 拖慢主链路 | 5s 超时、异常吞掉、失败只记录 |
| 多实例并发清理 | advisory lock；拿不到锁直接跳过 |
| 通知表膨胀 | 自带 30d 保留期 |
| 顶栏轮询压力 | 30s 一次、未读数单查询、页面隐藏时不轮询 |

---

## 8. Execute Log

| # | 动作 | 结果 |
| --- | --- | --- |
| 1 | 迁移 | `0010_notifications`：`notification` 表 + 两个索引（含未读部分索引）；降级/升级往返通过 |
| 2 | 通知服务 | 落库 → best-effort Webhook（SSRF + 5s 超时 + `delivery_error`）；列表/未读/单条已读/全部已读 |
| 3 | 清理服务 | `RetentionPolicy` + `MaintenanceService.run_once()`（`pg_try_advisory_xact_lock`）+ 每小时循环 + 手动端点 |
| 4 | 运行时钩子 | `run_failed` / `run_timed_out` / `approval_required`，全部 try/except 包裹 |
| 5 | 报告钩子 | `generate()` 成功后写 `report_generated`（带版本与 renderer） |
| 6 | 调度钩子 | 派发 `skipped`/`failed` 时写通知并带 `schedule_id` |
| 7 | API | `/notifications`（列表/未读数/已读/全部已读）、`POST /maintenance/run` |
| 8 | 视图 | `notify.js` 顶栏徽标（30s、页面隐藏暂停）+ 面板；`layout.html` 接入 |
| 9 | 测试 | 9 个清理 + 3 个通知集成测试；全量 388 passed / 1 skipped |

## 9. Verification Evidence

| 项 | 命令 / 操作 | 结果 |
| --- | --- | --- |
| 静态检查 | `uv run ruff check .` | `All checks passed!` |
| 全量测试 | `REPORTIFY_TEST_DATABASE_URL=… uv run pytest -q` | `388 passed, 1 skipped in 136.43s` |
| 清理 | `pytest tests/integration/test_maintenance.py` | 9 passed：旧行删除、新行保留、`expires_at`、锁互斥、通知保留 |
| 通知 | `pytest tests/integration/test_notifications_api.py` | 3 passed：报告通知 + 已读流转、超时通知 + Webhook 投递、待审批警告 |
| Webhook | Fake HTTP 端点 | 收到 `kind=run_timed_out`；通知行 `delivered_at` 非空 |
| 锁互斥 | 另一连接持有 xact lock | `run_once()` 返回 `{"skipped": 1}` |
| 迁移往返 | `alembic downgrade 0009` → `upgrade head` | 两向成功；`alembic current` = `0010 (head)` |

## 10. Plan-Execution Diff

| 项 | 计划 | 实际 | 原因 |
| --- | --- | --- | --- |
| HTTP 客户端 | 计划 `httpx` | 用 `httpx2` 并移入运行依赖 | 本项目随 PydanticAI/MCP 栈使用 `httpx2`，`httpx` 未安装 |
| 测试内改数据 | 计划复用 `execute_sql` | 异步测试内改用 `session_factory` | `execute_sql` 内部 `asyncio.run`，在异步测试里会报「cannot be called from a running event loop」 |
| 通知断言 | 计划按全表断言 | 按 `run_id` / `schedule_id` 过滤 | 测试库只在会话开始 TRUNCATE，用例之间会累积数据 |
| lint 范围 | `ruff check .` | 加 `extend-exclude` 排除根目录脚本 | 工作区里新增了与本项目无关的 `.douyin-port/` 与 `Underlying_Operations.py` |
| 测试数据库 | 计划复用 55432 容器 | 临时容器 `127.0.0.1:15432` | Windows 把 55399–55498 列为保留端口，原端口无法绑定（环境问题，未改仓库配置） |

## 11. Review Verdict

| 轴 | 检查项 | 结论 | 证据 |
| --- | --- | --- | --- |
| Axis-1 | 目标与验收明确 | PASS | §1（8 条） |
| Axis-1 | 逐条验证 | PASS | §9（7 项证据） |
| Axis-2 | Checklist 完成 | PASS | §5.4 |
| Axis-2 | 偏差记录 | PASS | §10（5 项） |
| Axis-3 | 安全 | PASS | Webhook 过 SSRF 校验；URL 不进 `/config`；凭据无明文；清理只按时间 |
| Axis-3 | 正确性 | PASS | 388 项测试；真实 Webhook 端点；advisory lock 互斥实测 |
| Axis-3 | 可维护性 | PASS | 通知/清理各自独立服务；钩子全部 best-effort |
| Axis-3 | 未覆盖项 | PARTIAL | 仅 Webhook 一种外部渠道；无不重试队列；UI 徽标无浏览器 E2E |

**Overall Verdict：PASS（附后续项）**。数据不再无限堆积，关键事件不再只存在于打开着的 SSE 连接里。

## 12. Gate

- 当前 `Review`，等待用户验收。
- 剩余：OAuth 2.1（MCP 授权）、ARQ worker + Redis 队列、上下文压缩。
