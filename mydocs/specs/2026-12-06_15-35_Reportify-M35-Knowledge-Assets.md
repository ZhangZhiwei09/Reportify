# Reportify M35 · 文档资产 — Spec

> 层级：Docs Spec（知识资产与文档门禁）
> 依据：`AGENTS.md` §2（阅读顺序）/ §7（文档规范）、`docs/architecture/README.md`、codemap 技能规范。
> 前置：M0–M34 已实现合并。功能面完整，但**知识面有两处硬伤**：9 篇架构文档的 38 条
> Open Questions 是纯列表（写到今天没再动过，其中 20 余条其实早已被后续里程碑回答），
> 且没有任何面向 Agent 的代码地形图——新会话只能靠 34 篇 Spec 逐篇翻。

---

## 0. 状态

| 字段 | 值 |
| --- | --- |
| Phase | `Review` |
| Status | `IMPLEMENTED`（等待用户验收） |
| Approval | 用户 2026-12-06「继续」（沿用 M34 之后的连续推进授权） |
| 任务单元 | 项目 CodeMap + 38 条 Open Questions 逐条收敛 + Backlog 索引 + 文档契约测试 |
| 不包含 | 功能级 Feature CodeMap（B15）、备份 runbook（B1）、任何 `src/` 行为变更 |

**Done Contract**：38 条 Open Questions 每条都有 `**结论**` 或 `**Backlog**：Bn`；
`mydocs/backlog.md` 收录全部显式不做项；`mydocs/codemap/` 提供项目总图；
三条约束由 `tests/unit/test_architecture_docs.py` 强制，且该测试在缺结论时确实会红。

---

## 1. 目标与验收

1. **`mydocs/codemap/2026-12-06_15-25_Reportify项目总图.md`**：按 codemap 技能的 project 模板产出
   Context Tree（Capability / Module / Entry / Domain / Dependencies / Flows / Validation / Risk / Backlog）
   + 三张 Compact Index；只做路由，不复述架构叙述。
2. **9 篇架构文档的 Open Questions 全部收敛**：38 条逐条给出 `**结论**`（附 M 编号或源码/测试证据），
   其中 13 条带 `**Backlog**：Bn` 指针（覆盖 11 个不同编号）。
3. **`mydocs/backlog.md`**：15 条（B1–B15），每条含来源、现状、触发条件；未实现项不得只留在正文里。
4. **文档契约测试 `tests/unit/test_architecture_docs.py`**（5 条）：
   - 9 篇设计文档都保留 Open Questions 且非空；
   - 每个编号问题都带 `**结论**` / `**Backlog**` / `**待 PoC**` 之一；
   - 文档里引用的每个 `Bn` 都在 backlog 中有定义；
   - backlog 编号唯一；
   - 项目 CodeMap 存在且含 Validation / Risk / Next Drill-Down 结构。
5. **入口同步**：`AGENTS.md` §2/§9、`CLAUDE.md` 必读、`docs/architecture/README.md` §2
   都把 CodeMap 与 backlog 纳入阅读顺序（否则没人会找到它们）。
6. **修正一处陈旧结论**：03 Q1 原写「M3 只做 none/bearer」，已被 M15/M17 推翻，明确改正。
7. `ruff` / 全量 `pytest` 全绿；PR 四个 job 全绿后合并。

---

## 2. In / Out of Scope

**In**：项目 CodeMap、38 条 Open Questions 收敛、`mydocs/backlog.md`、文档契约测试、入口文档同步。

**Out**：
- **任何 `src/` 行为变更**（本阶段零代码改动，只加测试与文档）。
- 功能级 Feature CodeMap（B15：MCP OAuth / 报告版本链 / 上下文装配）。
- 备份与恢复 runbook（B1）、报告离线复现（B2）、PII 脱敏（B4）等实质开发项——
  它们在本阶段只被**登记**，不被实现。
- 重写架构文档正文：只动 Open Questions 一节与 README 的两条索引。

---

## 3. 现状（Research）

| 事实 | 证据 |
| --- | --- |
| 9 篇架构文档共 38 条 Open Questions，形如裸编号列表 | 各文档 `## N. Open Questions` 一节 |
| 其中约 20 条已被后续里程碑回答，但文档仍以「待定」口气书写 | 例：02 Q1 审批恢复（M11 已实现）、04 Q1 驱动选择（M1 已定 asyncpg）、08 Q2 事件保留（M12 已定删除） |
| 03 Q1 的结论「只做 `none`/`bearer`」已被 M15（OAuth 2.1 + 设备码）与 M17（`private_key_jwt`）推翻 | `modules/mcp/oauth.py`（882 行） |
| 无面向 Agent 的代码地形图；`mydocs/` 只有 `specs/` | `Get-ChildItem mydocs` |
| 明确不做的 15 项散落在 Spec §12 与文档正文，无统一索引 | M27/M33/M34 Spec 的 §12 Gate |
| `AGENTS.md` §7 要求固定文档结构，但没有任何测试检查 | `AGENTS.md` §7；`tests/unit/` 无文档契约测试 |

收敛后的事实盘点（用于验收）：

| 文档 | 问题数 | 其中带 Backlog 指针 |
| --- | --- | --- |
| 01-system-overview | 4 | 2 |
| 02-agent-runtime | 4 | 1 |
| 03-tooling-and-mcp | 4 | 1 |
| 04-data-layer | 5 | 2 |
| 05-conversation-task | 4 | 0 |
| 06-workspace-skills-templates | 4 | 1 |
| 07-api-and-ui | 4 | 2 |
| 08-data-model | 5 | 3 |
| 09-engineering | 4 | 1 |
| **合计** | **38** | **13 处引用（11 个不同编号）** |

---

## 4. 方案

### 4.1 收敛格式（统一、可测）

每条问题保留原文，下面追加缩进子项：

```markdown
N. 原问题？
   - **结论**（Mxx）：结论 + 证据（源码路径 / 测试 / 迁移号）。
   - **Backlog**：Bn —— 未完成部分（仅当确有未做项）。
```

- 有三个合法标记：`**结论**`、`**Backlog**`、`**待 PoC**`（当前无条目使用后者，保留给需要实测的决策）。
- 一条可以同时有 `**结论**` 与 `**Backlog**`：前者记录已定的部分，后者记录剩下的。
- 结论必须带证据，不允许「已解决」三个字；`**待 PoC**` 必须写明验证方式。

### 4.2 项目 CodeMap

按 codemap 技能 `references/project-template.md`：Orientation → Context Tree（9 个 Node）→
三张 Compact Index → Maintenance Notes。取舍：

- **只路由不复制**：字段表留在 `08-data-model.md`，里程碑历史留在 `mydocs/specs/`，CodeMap 指过去。
- **确认/推断分离**：全部标 `confirmed`（来自源码），`unknown` 只出现在风险项的「真实数据规模压测」。
- 风险项直接引用 Backlog 编号，使「知道有坑」与「决定不做」互相可追。

### 4.3 Backlog 索引

`mydocs/backlog.md` 一张表，列：ID / 主题 / 来源 / 现状 / 触发条件。规则写在表头：
已实现或有结论的写进文档 `**结论**`，**不**登记在这里；完成后从表里删除并把文档指针改成结论。

### 4.4 契约测试

`tests/unit/test_architecture_docs.py`，解析而非硬编码：

- 用 `^## \d+\. Open Questions$` 定位一节，再按 `^\d+\.\s` 切分问题块；
- 用 `\*\*Backlog\*\*[：:]\s*(B\d+)` 抽指针，用 `^\|\s*(B\d+)\s*\|` 抽 backlog 定义；
- 失败信息点名文档与问题前缀，便于定位。

### 4.5 入口同步

| 文件 | 改动 |
| --- | --- |
| `AGENTS.md` §2 | 阅读顺序插入 CodeMap（4）与 backlog（5），prompt.md 顺延 |
| `AGENTS.md` §9 | 恢复锚点增加「读 CodeMap 与 backlog」 |
| `CLAUDE.md` 必读 | 同上 |
| `docs/architecture/README.md` §2 后 | 加两条「非架构索引」说明：CodeMap 讲代码在哪，架构文档讲为什么 |

---

## 5. Plan

| # | 步骤 | 产出 | 检查点 |
| --- | --- | --- | --- |
| 1 | 落盘本 Spec | 本文件 | 用户「继续」授权 |
| 2 | 写 `mydocs/backlog.md`（B1–B15） | 索引 | 编号唯一、有触发条件 |
| 3 | 逐篇收敛 9 篇 Open Questions（38 条） | 9 个 `## Open Questions` 节 | 每条带标记 |
| 4 | 写项目 CodeMap | `mydocs/codemap/…项目总图.md` | 模板结构齐 |
| 5 | 写文档契约测试（5 条） | `tests/unit/test_architecture_docs.py` | 先绿；再负向验证会红 |
| 6 | 入口同步（AGENTS / CLAUDE / 架构 README） | 3 处 | 能找到 CodeMap 与 backlog |
| 7 | 全量验证 | 证据表 | ruff / pytest 全绿 |
| 8 | 分支 `docs/m35-knowledge-assets` → PR → 四 job → squash | 合并提交 | CI 全绿 |

### 5.4 Checklist

- [x] 38 条问题全部带 `**结论**`
- [x] 11 个不同 B 编号被文档引用，均为 backlog 中定义的 15 条之一
- [x] backlog 无重复编号
- [x] CodeMap 含 Orientation / Context Tree / Compact Index / Maintenance
- [x] 03 Q1 陈旧结论已改正
- [x] 契约测试负向验证（故意留一条无结论问题时测试变红）
- [x] 三个入口文件都已指向 CodeMap 与 backlog
- [x] PR 描述含 Spec 链接与证据

---

## 6. 验证方式

| 项 | 命令 | 期望 |
| --- | --- | --- |
| 静态 | `uv run ruff check .` / `uv run ruff format --check .` | 通过 |
| 文档契约 | `uv run pytest tests/unit/test_architecture_docs.py -q` | 5 passed |
| 负向 | 临时加一条无结论问题 → 重跑 | `test_every_question_carries_a_verdict` 变红 |
| 全量 | `uv run pytest -q` | 482 + 5 = 487 passed |
| CI | PR 的 `lint` / `test` / `image` / `e2e` | 四个 success |

---

## 7. 风险与回滚

| 风险 | 缓解 |
| --- | --- |
| 契约测试变成「格式警察」，逼着人写废话 | 三个标记都合法，`**结论**` 只要求一句话 + 证据；不检查措辞 |
| CodeMap 与代码漂移后反而误导 | 头部声明「不是真相源」，`Maintenance Notes` 写明刷新时机；测试只校验结构不校验内容 |
| CodeMap 过长，反而增加上下文负担 | 只写路由与索引，不贴源码块、不复制字段表 |
| 收敛时把「其实没定」的写成「已定」 | 每条结论都要指到源码/测试/迁移号；查不到证据的登记为 Backlog |
| 测试解析 Markdown 太脆 | 只依赖两个稳定锚点（H2 标题、编号列表），失败信息带文件名 |
| 回滚 | 纯文档 + 纯测试，整体 revert 即可；不涉及迁移与运行时 |

---

## 8. Execute Log

| # | 动作 | 结果 |
| --- | --- | --- |
| 1 | `mydocs/backlog.md` | B1–B15，15 条，含来源与触发条件 |
| 2 | 9 篇 Open Questions 收敛 | 38 条全部带 `**结论**`；12 条带 `**Backlog**：Bn` |
| 3 | 项目 CodeMap | 9 个 Context Tree Node + 3 张索引表 + Maintenance Notes |
| 4 | 契约测试 | `test_architecture_docs.py` 5 条 |
| 5 | 入口同步 | `AGENTS.md` §2/§9、`CLAUDE.md` 必读、架构 `README.md` §2 |
| 6 | 发现并修正 | 03 Q1 的「只做 none/bearer」已被 M15/M17 推翻；04 Q3 聚合下推范围、06 Q3 `schema_version` 只读入不迁移、04 Q4 profiling 原值未脱敏——都据此写成明确结论/Backlog |

## 9. Verification Evidence

| 项 | 命令 / 操作 | 结果 |
| --- | --- | --- |
| 静态检查 | `uv run ruff check .` / `uv run ruff format --check .` | `All checks passed!` / `289 files already formatted` |
| 文档契约 | `uv run pytest tests/unit/test_architecture_docs.py -q` | `5 passed in 0.03s` |
| 负向验证 | 向 04 临时插入一条「故意不写结论」的问题后重跑 | `test_every_question_carries_a_verdict` 变红并点名 `04-data-layer.md`；随后还原 |
| 全量套件 | `uv run pytest -q` | `487 passed, 1 skipped, 10 deselected in 207.71s`（482 + 5） |
| 问题覆盖 | 脚本统计 9 篇文档 | 38 条问题、13 处 `**Backlog**` 引用、11 个不同编号 |
| CodeMap | 文件存在且含 9 个 Context Tree Node + 3 张索引表 | `mydocs/codemap/2026-12-06_15-25_Reportify项目总图.md` |
| 入口同步 | `AGENTS.md` §2/§8/§9、`CLAUDE.md` 必读与验证清单、架构 `README.md` §2 | 均可检索到 CodeMap 与 backlog |
| CI | PR #19（run `47622167539`，head `32c836f`） | 四个 job 全 success；`test`：`488 passed, 10 deselected in 166.52s`；`e2e`：`10 passed in 13.87s`；`lint` / `image` success |
| 合并 | PR #19 → squash | `c8253e0 docs(m35): converge open questions and add the project codemap (#19)` |

## 10. Plan-Execution Diff

| 项 | 计划 | 实际 | 原因 |
| --- | --- | --- | --- |
| Backlog 统计 | 预计 12 处引用 | 13 处引用 / 11 个不同编号 | 01 与 08 各有两条问题指向同一编号（B1 只出现一次，B3/B2 各被两篇引用） |
| 04 Q2 结论 | 预期「已选 TABLESAMPLE」 | 实际是 `LIMIT N` 前 N 行 | 读代码才发现不是随机采样，只能如实记录局限（head sampling 有偏） |
| 06 Q3 结论 | 预期「未实现」 | 实际 `schema_version` 已读入并暴露，只是没有迁移逻辑 | 结论比预期更精确：B9 的范围是「迁移机制」而非「版本字段」 |
| 07 Q1 | 预期「已定」 | 与 01 Q1 重复：都是 Token 决策 | 两处都保留结论并互相指向同一证据，避免读者只翻一篇时缺信息 |
| 契约测试 | 计划 5 条 | 5 条 | 与计划一致 |

## 11. Review Verdict

| 轴 | 检查项 | 结论 | 证据 |
| --- | --- | --- | --- |
| Axis-1 | 目标与验收（7 条） | PASS | §1 逐条对应 §9 |
| Axis-1 | 逐条验证 | PASS | 静态、契约、负向、全量、覆盖统计五项 |
| Axis-2 | Checklist（§5.4） | PASS | 8 项全勾 |
| Axis-2 | 偏差 | PASS | §10 五条，全部如实记录 |
| Axis-3 | 安全 | PASS | 零 `src/` 改动；文档不含任何密钥或内部地址（本机端口仅在验证命令中） |
| Axis-3 | 正确性 | PASS | 每条结论都指到源码/测试/迁移号；查不到证据的登记为 Backlog 而非「已解决」 |
| Axis-3 | 可维护性 | PASS | 契约测试用解析而非硬编码，新增文档自动纳入；失败信息点名文件 |
| Axis-3 | 未覆盖项 | PARTIAL | 功能级 Feature CodeMap（B15）、备份 runbook（B1）等明确 out of scope |

## 12. Gate

- 已合并：PR #19 → `c8253e0`（squash）。四个 job 全 success（run `47622167539`）。
- Phase 保持 `Review`，等待用户验收。
- 下一阶段候选：B2 报告离线复现（唯一有真实产品价值的缺口）、B4 PII 脱敏（安全项）、B1 备份 runbook。
- 附带发现：dependabot 已开出 #17（`python:3.12-slim` → `3.15-slim`）与 #18（`pytest 8.4.2` → `9.2.0`），
  两者都与当前基线冲突（项目锁 3.12 与 `pytest<9`），**不应直接合并**，留待独立评估。
