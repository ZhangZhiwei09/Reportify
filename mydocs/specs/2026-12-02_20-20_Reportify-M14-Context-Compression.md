# Reportify M14 · Context Compression — Spec

> 层级：Feature Spec（上下文工程）
> 依据：`02-agent-runtime.md` §8（装配规则、token 预算、裁剪顺序）、`09-engineering.md` §5。
> 前置：M0–M13 已实现（含 M13 的 worker 拓扑）。此前只有「指令段按预算丢弃 + 截断」，**历史消息没有预算**：
> 40 条上限内每条最多 8k 字符，长会话会超出模型窗口且无任何压缩。

---

## 0. 状态

| 字段 | 值 |
| --- | --- |
| Phase | `Review` |
| Status | `IMPLEMENTED`（等待用户验收） |
| Approval | 用户指令「ARQ worker + Redis 队列、上下文压缩」（2026-12-02） |
| 任务单元 | 历史消息字符预算、保留最近 N 条、较早消息的确定性摘要、`plan` 事件可观测性 |
| 不包含 | LLM 摘要调用、语义检索、跨会话记忆（M10 已独立）、token 精确计数 |

**Done Contract**：历史超过预算时只发送最近 N 条，较早内容折叠为有界摘要（角色 + 文本前缀）；
摘要进入指令且可被预算裁剪；`plan` 事件记录 `history_messages` / `history_compressed`；
不改变既有 run 行为与事件契约。

---

## 1. 目标与验收

1. `history_char_budget`（默认 48000，0 关闭）、`history_keep_recent`（默认 8）、`history_digest_chars`（默认 2000）。
2. 历史总字符 ≤ 预算时不改动；超预算时保留最近 `keep_recent` 条，丢弃其余。
3. 被丢弃消息生成确定性摘要：`- [用户/助手] 文本前 160 字符`，总长不超过 `digest_chars`，按「新→旧」填充后还原顺序。
4. 摘要以「会话历史摘要（较早消息已压缩）」段落进入指令，`droppable=True`（预算紧张时优先于平台不变量被丢弃）。
5. `ContextBundle` 暴露 `history_messages`、`history_compressed`；`plan` 事件记录同名两个字段。
6. 压缩只在内存中进行：`history_blob` 与 `message` 表仍保存完整历史。
7. 不使用 LLM 生成摘要（无额外调用、无编造风险）。
8. `ruff`、`pytest` 全绿（含既有 395 项）。

---

## 2. In / Out of Scope

**In**：`ContextAssembler` 的 `compress_history()`、配置项、`plan` 事件字段、单元/集成测试、文档回写。

**Out**：LLM 摘要、向量检索、跨会话上下文、token 级计费估算、摘要持久化。

---

## 3. Research Findings

| 事实 | 结论 | 影响 |
| --- | --- | --- |
| `history_message_limit=40`、`max_message_chars=8000` 仅限制单条与条数 | 上限可达 320k 字符 | 需要总字符预算 |
| `_fit()` 只裁剪**指令**，历史独立发送 | 历史不受预算约束 | 压缩必须在历史侧做 |
| 历史来自 `history_blob` 或 message 重建 | 两条路径都经过 `build()` | 一处压缩覆盖全部入口 |
| 摘要若要 LLM 生成，会引入额外模型调用与不确定性 | 采用确定性前缀摘要 | 可测试、可复现 |

---

## 4. Open Questions（默认决策）

| # | 问题 | 决策 |
| --- | --- | --- |
| Q1 | 摘要方式 | 确定性截断摘要（角色 + 前 160 字符），不调用模型 |
| Q2 | 摘要放哪 | 指令段落（droppable），不伪造历史消息角色 |
| Q3 | 保留策略 | 最近 `keep_recent` 条完整保留（含当前目标相关上下文） |
| Q4 | 预算关闭 | `history_char_budget=0` |
| Q5 | 可观测 | `plan` 事件 + `warnings` 各记一条，UI 无需改动 |
| Q6 | 是否持久化摘要 | 否：每次 run 从完整历史重新计算，避免摘要漂移 |

---

## 5. Plan（Contract）

### 5.1 File Changes

| 路径 | 动作 | 内容 |
| --- | --- | --- |
| `src/reportify/modules/runtime/context.py` | 更新 | `HistoryDigest`、`compress_history()`、`build()` 接线、摘要段 |
| `src/reportify/core/config.py` | 更新 | 三个预算配置 |
| `src/reportify/bootstrap.py` | 更新 | 装配参数透传 |
| `src/reportify/modules/runtime/runtime.py` | 更新 | `plan` 事件 `history_messages` / `history_compressed` |
| `src/reportify/api/routes/system.py` | 更新 | `/config.limits.history_char_budget` |
| `tests/unit/test_context_compression.py` | 新增 | 纯函数边界与摘要行为 |
| `tests/integration/test_context_compression.py` | 新增 | 真实会话的压缩与不压缩 |

### 5.2 关键签名

```python
@dataclass(frozen=True)
class HistoryDigest:
    dropped_messages: int
    dropped_chars: int
    text: str


def compress_history(
    messages: list[ModelMessage],
    *,
    budget: int,
    keep_recent: int,
    digest_chars: int,
    per_message_chars: int = 160,
) -> tuple[list[ModelMessage], HistoryDigest | None]: ...
```

### 5.3 行为细节

- `budget <= 0` 或历史为空 → 原样返回，`digest=None`。
- `total <= budget` → 原样返回（保持对象同一性，测试可断言 `is`）。
- 否则保留最后 `keep_recent` 条（至少 1 条）；摘要按「新→旧」读取被丢弃消息，超过 `digest_chars` 即停止，
  再反转输出，保证最近丢弃的内容优先保留。
- 摘要段落文本：`## 会话历史摘要（较早消息已压缩）` + 省略条数与字符数 + 摘要行。
- `warnings` 追加 `history compressed: dropped N messages`，随 `plan` 事件暴露。
- `history_blob` 不被改写；下一次 run 依旧从完整历史重新压缩。

### 5.4 Checklist

- [x] 1. 纯函数 + 边界测试。
- [x] 2. 装配接线与配置。
- [x] 3. `plan` 事件与 `/config`。
- [x] 4. 真实会话集成测试。
- [x] 5. 全量回归。

---

## 6. 验证方式

| 项 | 命令 / 操作 | 期望 |
| --- | --- | --- |
| 静态检查 | `uv run ruff check .` | 通过 |
| 单测 | `pytest tests/unit/test_context_compression.py` | 5 passed |
| 集成 | `pytest tests/integration/test_context_compression.py` | 2 passed |
| 全量 | `uv run pytest -q` | 全绿 |

---

## 7. 风险与回滚

| 风险 | 缓解 |
| --- | --- |
| 摘要丢失关键细节 | 只丢弃超出预算的较早消息；最近 8 条完整保留 |
| 摘要段挤占指令预算 | 段落可裁剪；`digest_chars` 有上限 |
| 历史对象被意外改写 | `compress_history` 不修改入参；测试断言同一性 |
| 行为回退 | `history_char_budget=0` 即恢复 M13 行为 |

---

## 8. Execute Log

| # | 动作 | 结果 |
| --- | --- | --- |
| 1 | 纯函数 | `HistoryDigest` + `compress_history()`；新→旧填充摘要、反转输出、字符上限 |
| 2 | 接线 | `build()` 先压缩再装配摘要段；`ContextBundle` 增加两个字段 |
| 3 | 可观测 | `plan.history_messages` / `plan.history_compressed`；`warnings` 记录丢弃条数；`/config.limits` 暴露预算 |
| 4 | 配置 | `history_char_budget=48000`、`history_keep_recent=8`、`history_digest_chars=2000` |
| 5 | 测试 | 5 个纯函数单测 + 2 个真实会话集成；全量 402 passed |

## 9. Verification Evidence

| 项 | 命令 / 操作 | 结果 |
| --- | --- | --- |
| 静态检查 | `uv run ruff check .` | `All checks passed!` |
| 全量测试 | `REPORTIFY_TEST_DATABASE_URL=… REPORTIFY_TEST_REDIS_URL=… uv run pytest -q` | `402 passed, 1 skipped in 114.75s` |
| 单测 | `pytest tests/unit/test_context_compression.py` | 5 passed（未超预算/超预算/摘要上限/空历史/关闭） |
| 集成 | `pytest tests/integration/test_context_compression.py` | 2 passed（24 条长消息 → 保留 4 条 + 摘要；短历史不压缩） |
| 摘要内容 | 真实会话 | 指令含「会话历史摘要」，含最近被丢弃的 `回答9`，最新保留消息完整 |

## 10. Plan-Execution Diff

| 项 | 计划 | 实际 | 原因 |
| --- | --- | --- | --- |
| 摘要算法 | 计划「确定性前缀」 | 同：新→旧填充后反转 | 让最近丢弃的内容优先进入有限摘要 |
| 摘要位置 | 计划指令段 | 同，插在「长期记忆」之后 | 保持「平台不变量 → 用户偏好 → 记忆 → 历史摘要 → 任务」的信息梯度 |
| 段落丢弃顺序 | 计划可裁剪 | 同；排在最末尾的 template/skills 之后 | 预算极紧时仍优先保留摘要 |
| `history_blob` | 计划不改 | 同 | 避免摘要漂移，下一次重新计算 |

## 11. Review Verdict

| 轴 | 检查项 | 结论 | 证据 |
| --- | --- | --- | --- |
| Axis-1 | 目标与验收明确 | PASS | §1（8 条） |
| Axis-1 | 逐条验证 | PASS | §9（5 项证据） |
| Axis-2 | Checklist 完成 | PASS | §5.4 |
| Axis-2 | 偏差记录 | PASS | §10（4 项） |
| Axis-3 | 安全 | PASS | 摘要来自已存在的对话文本，不引入外部内容；不调用模型 |
| Axis-3 | 正确性 | PASS | 402 项测试；真实 24 条消息压缩验证 |
| Axis-3 | 可维护性 | PASS | 压缩为纯函数，装配层只接线 |
| Axis-3 | 未覆盖项 | PARTIAL | 无 token 级精确预算；无 LLM 语义摘要；摘要质量未做人工评估 |

**Overall Verdict：PASS（附后续项）**。长会话不再无限膨胀，且行为可开关、可观测、可回退。

## 12. Gate

- 当前 `Review`，等待用户验收。
- 剩余：OAuth 2.1（MCP 授权）。
