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
| B5 | MCP 工具结果缓存 | 03 Q4 | 只缓存工具清单，不缓存调用结果；PydanticAI `MCPToolset` 没有调用级钩子，缓存需要自建代理工具层 | 出现高频重复只读调用、且外部 API 有配额压力时 |
| B8 | 多 Model Provider 切换点 | 01 Q4 | 只有 DeepSeek 配置项，`agent_factory.py` 是唯一构造点，不做抽象层 | 出现第二个必须支持的真实模型供应商 |
| B12 | 跨主机多 worker 压测 | M27 | 压测只在单机多进程验证；跨主机需要 ≥2 台机器 | 有第二台可压测主机 |
| B13 | 移动端适配 | M33 | 控制台定位为桌面工具，E2E 只覆盖两个桌面视口 | 明确要求手机端使用 |
| B14 | 真实公网 MCP server 端到端 | M35 | OAuth 全链路只在 `tests/integration/fake_oauth.py` 上验证过 | 接入第一个真实 OAuth MCP server 时 |
| B15 | 功能级 Feature CodeMap | M35 | 目前只有项目总图（`mydocs/codemap/`）；能力级深潜图按需再补 | 某个能力需要独立深潜（如 MCP OAuth 全链路） |
