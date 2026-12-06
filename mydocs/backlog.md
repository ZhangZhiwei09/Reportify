# Reportify Backlog

> 所有**明确知道没做、但决定不做或暂时不做**的事项都登记在这里。
> 架构文档的 Open Questions 用 `**Backlog**：Bn` 引用本表；`tests/unit/test_architecture_docs.py`
> 会校验「被引用的编号一定存在」，因此不存在指向空气的 backlog 指针。
>
> 规则：
> - 已实现或有明确结论的，写进架构文档的 `**结论**`，**不**登记在这里。
> - 每条必须有触发条件——什么情况下它值得被捡起来。
> - 完成后从本表删除，并把架构文档里的 `**Backlog**` 改成 `**结论**`（附 M 编号与证据）。

| ID | 主题 | 来源 | 现状 | 触发条件 |
| --- | --- | --- | --- | --- |
| B1 | 备份与恢复 runbook | 01 Q2、09 §6 | 09 只有一句「PostgreSQL 逻辑备份 + workspace/reports 目录」，无脚本、无演练记录 | 首次真实部署或首次数据丢失事故前 |
| B2 | 报告离线复现（`dataset_snapshot` 存统计摘要） | 04 Q5、08 Q3 | 快照只存 SQL 与元数据；数据变了就解释不了旧报告 | 用户需要「半年前这份报告为什么这么算」时 |
| B3 | `history_blob` 存储增长治理 | 02 Q3、08 Q1 | 仍按 run 全量保存；M14 只压缩**送入模型**的上下文，不压缩存储 | 单库 `history_blob` 超过 10GB 或备份时间明显变长 |
| B4 | Profiling 样本值脱敏 | 04 Q4 | `profiling.py` 把前 20 个去重原值写进 `sample_values`，无 PII 检测 | 接入含个人信息的数据源之前（**安全项，优先于功能项**） |
| B5 | MCP 工具结果缓存 | 03 Q4 | 只缓存工具清单，不缓存调用结果 | 出现高频重复只读调用、且外部 API 有配额压力时 |
| B6 | 报告库搜索与筛选 | 07 Q4 | `/reports` 只按时间列出，无搜索、无筛选 | 报告数量过百 |
| B7 | MCP 审计导出 CSV | 07 Q3 | `/mcp` 审计只读展示 | 需要离线对账或外部审计 |
| B8 | 多 Model Provider 切换点 | 01 Q4 | 只有 DeepSeek 配置项，`agent_factory.py` 是唯一构造点，不做抽象层 | 出现第二个必须支持的真实模型供应商 |
| B9 | 模板 `schema_version` 迁移机制 | 06 Q3 | `TemplateMeta.schema_version` 已读入并暴露，但没有迁移逻辑，不兼容模板只能人工改 | 首次出现破坏性模板结构升级 |
| B10 | `workspace/` 示例初始化命令 | 09 Q4 | 仓库不含示例 workspace，用户需照 06 文档手写 | 新用户首次上手成本成为反馈焦点 |
| B11 | `message.payload` schema 版本字段 | 08 Q4 | 事件与消息 payload 无版本号，结构演进只能靠兼容读 | 首次需要不兼容修改 payload 结构 |
| B12 | 跨主机多 worker 压测 | M27 | 压测只在单机多进程验证；跨主机需要 ≥2 台机器 | 有第二台可压测主机 |
| B13 | 移动端适配 | M33 | 控制台定位为桌面工具，E2E 只覆盖两个桌面视口 | 明确要求手机端使用 |
| B14 | 真实公网 MCP server 端到端 | M35 | OAuth 全链路只在 `tests/integration/fake_oauth.py` 上验证过 | 接入第一个真实 OAuth MCP server 时 |
| B15 | 功能级 Feature CodeMap | M35 | 目前只有项目总图（`mydocs/codemap/`）；能力级深潜图按需再补 | 某个能力需要独立深潜（如 MCP OAuth 全链路） |
