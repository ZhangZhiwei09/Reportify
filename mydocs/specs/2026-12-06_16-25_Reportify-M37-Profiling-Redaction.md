# Reportify M37 · Profiling 脱敏 — Spec

> 层级：Security Spec（数据层 · PII）
> 依据：`docs/architecture/04-data-layer.md` §5/§9、`08-data-model.md` §11、`mydocs/backlog.md` B4。
> 前置：B4 是台账里**唯一的安全项**。`profiling.py` 把每列前 20 个去重原值写进 `sample_values`，
> 同时把 `value_counts()` 的取值写进 `top_values`——这两份原值会进
> ① `column_metadata.stats`（控制台 `/metadata` 可读）、② `profile_dataset` 工具返回（**进入模型上下文，出站到 DeepSeek**）。

---

## 0. 状态

| 字段 | 值 |
| --- | --- |
| Phase | `Review` |
| Status | `IMPLEMENTED`（等待用户验收） |
| Approval | 用户 2026-12-06「继续」（沿用 M34 之后的连续推进授权） |
| 任务单元 | PII 识别 + 摘要脱敏 + 三档策略配置 + 文档/台账回写 |
| 不包含 | 全库 PII 扫描、字段级访问控制、审批流改造、对历史 `column_metadata.stats` 的回填清洗 |

**Done Contract**：默认配置下，被判定为敏感的列在 `ColumnProfile` 中**不出现任何原始值**
（`sample_values`、`top_values` 为空，`min/max/mean/std` 置空），保留 `null_ratio`、`distinct_count` 与
`sensitive=True`；非敏感列行为不变；`raw` 只能显式开启；B4 从台账删除。

---

## 1. 目标与验收

1. **识别**（`modules/connectors/redaction.py`）：
   - 名称启发式：按 `_`/`-`/驼峰切词，命中 `email`/`phone`/`first_name`/`last_name`/`full_name`/
     `surname`/`address`/`ssn`/`passport`/`iban`/`card`/`ip`/`token`/`password` 等词即敏感；
     **不含裸 `name`**，避免 `column_name`/`table_name` 误伤；
   - 取值启发式：邮箱、IPv4、SSN、IBAN、13–19 位卡号（**Luhn 校验**）、带分隔符的电话；
     命中比例 ≥50% 才判定（避免一两个值误伤整列）；
   - 合并策略：名称命中即敏感；名称未命中才看取值比例。
2. **脱敏**：敏感列 `top_values=[]`、`sample_values=[]`、`min=max=mean=std=None`、
   `sensitive=True`，并追加 warning `values redacted: sensitive column`；
   `null_ratio` / `distinct_count` 保留——它们足以支撑「这一列能不能用来分组」的判断。
3. **三档策略**（`REPORTIFY_PROFILING_SAMPLE_MODE`）：
   - `mask_sensitive`（默认）：只脱敏识别出的敏感列；
   - `none`：所有列都脱敏（对外暴露环境的保守档）；
   - `raw`：显式关闭脱敏，仅用于本地调试，文档标注风险。
4. **配置同步**：`.env.example` 增加该项（M34 的 `test_env_example.py` 会强制）；
   `Settings` 与 `ProfilingService` 构造注入。
5. **不泄露路径**：脱敏发生在 `_profile_column` 内、构造 `ColumnProfile` 之前，
   因此 `column_metadata.stats` 与工具返回**都**是脱敏后的；单元测试断言序列化结果里没有原始值。
6. **不误伤**：`mask_sensitive` 下 `events.status`、`events.duration` 仍保留样本与极值（集成测试）。
7. `ruff` / 全量 `pytest` 全绿；PR 四个 job 全绿后合并。

---

## 2. In / Out of Scope

**In**：PII 识别（名称 + 取值）、profile 脱敏、三档配置、`.env.example`、04/08 文档、backlog B4 关闭、codemap 风险项更新、单元 + 集成测试。

**Out**：
- 全库 PII 扫描 / 数据分级 / 字段级权限（需要产品与管理面设计）。
- 历史 `column_metadata.stats` 的清洗回填：**不做**——已在文档写明「M37 之前生成的 stats 可能含原值」，
  需要时用 `REPORTIFY_PROFILING_SAMPLE_MODE=none` 重新 profile 覆盖。
- 报告与查询结果中的 PII：`dataset_snapshot.summary` 在 M36 已只存聚合。
- 审批流 / 审计日志改造。

---

## 3. 现状（Research）

| 事实 | 证据 |
| --- | --- |
| `sample_values` = 前 20 个去重**原值** | `profiling.py:155` |
| `top_values` = `value_counts()` 的**取值** + 计数 | `profiling.py:151-154` |
| 两者都被写进 `column_metadata.stats` | `profiling.py:112`（`profile.model_dump`） |
| 同一个 profile 被工具返回给模型 | `modules/tools/builtin.py:profile_dataset`（`model_dump_json`） |
| `/metadata` 页面读 `column_metadata.stats` | `api/routes/data_sources.py`、`static/views/metadata.js` |
| 04 Q4 登记的结论是「两者都没做」 | `04-data-layer.md` Open Questions |
| 无任何现有脱敏/掩码代码 | `grep -i 'pii\|redact\|mask' src/` 为空 |

---

## 4. 方案

### 4.1 识别规则

```text
sensitive(name, values) =
    name_tokens(name) ∩ SENSITIVE_TOKENS ≠ ∅
    or ratio(matching_values, values) ≥ 0.5
```

- 切词：`re.split(r"[^a-z0-9]+", name.lower())`，另加驼峰切分；
- `SENSITIVE_TOKENS`（节选）：`email` `mail` `phone` `mobile` `tel` `first_name` `last_name`
  `full_name` `surname` `nickname` `address` `addr` `street` `postcode` `zip` `ssn`
  `social_security` `passport` `license` `iban` `card` `credit_card` `account` `ip` `token`
  `password` `secret` `cookie` `birth` `dob`；
- 取值模式：`EMAIL` / `IPV4` / `SSN` / `IBAN` / `CARD`(Luhn) / `PHONE`；
- 抖动保护：取值不足 3 个时只看名称。

### 4.2 脱敏后的 profile

```text
null_ratio, distinct_count        保留
min/max/mean/std                 置空（数值型敏感列的极值同样是信息泄露）
top_values, sample_values        空列表
sensitive                        True
warnings                         + "values redacted: sensitive column"
```

### 4.3 配置

```python
profiling_sample_mode: Literal["mask_sensitive", "none", "raw"] = "mask_sensitive"
```

`bootstrap.py`：`ProfilingService(session_factory, connector_registry, mode=settings.profiling_sample_mode)`。
`ProfilingService.__init__` 增加关键字参数，默认 `mask_sensitive`。

### 4.4 文档与台账

| 位置 | 改动 |
| --- | --- |
| `.env.example` | 新增 `REPORTIFY_PROFILING_SAMPLE_MODE=mask_sensitive` 与说明 |
| `04-data-layer.md` §5 | Profiling 契约注明「敏感列只出形状统计」 |
| `04-data-layer.md` §9 安全 | 写明两条出站路径（控制台 / 模型）与三档策略 |
| `04-data-layer.md` Q4 | 改为 `**结论**`（M37），删除 `**Backlog**：B4` |
| `08-data-model.md` §11 | `column_metadata.stats` 的 PII 约定 |
| `mydocs/backlog.md` | 删除 B4 |
| `mydocs/codemap/` 风险项 | 把 B4 改为「M37 已脱敏；历史 stats 需重跑」 |

---

## 5. Plan

| # | 步骤 | 产出 | 检查点 |
| --- | --- | --- | --- |
| 1 | 落盘本 Spec | 本文件 | 用户「继续」授权 |
| 2 | `redaction.py`（识别 + 常量） | 纯函数 | 名称/取值/Luhn/比例 |
| 3 | `ColumnProfile.sensitive` + `_profile_column` 脱敏 | 脱敏在构造前完成 | 无原值流出 |
| 4 | 三档模式 + Settings + bootstrap 注入 | 配置生效 | `.env.example` 同步 |
| 5 | 单元测试 | `test_profiling_redaction.py` | 识别、三档、不泄露、不误伤 |
| 6 | 集成测试 | 真实 `events` 表 | `none` 全脱敏；`mask_sensitive` 保留非敏感列 |
| 7 | 文档与台账回写 | 04/08/backlog/codemap | 文档契约测试仍绿 |
| 8 | 全量验证 + PR + 四 job + squash | 合并 | CI 全绿 |

### 5.4 Checklist

- [ ] 裸 `name` 不在敏感词表（`column_name` 不误伤）
- [ ] 卡号必须过 Luhn 才判定
- [ ] 取值命中需 ≥50%
- [ ] 脱敏后的 JSON 不含原始值（断言）
- [ ] 敏感列不输出 min/max/mean/std
- [ ] `none` 档全列脱敏；`raw` 档保持旧行为
- [ ] `.env.example` 已同步（M34 测试会验证）
- [ ] B4 已从 backlog 删除

---

## 6. 验证方式

| 项 | 命令 | 期望 |
| --- | --- | --- |
| 静态 | `uv run ruff check .` / `uv run ruff format --check .` | 通过 |
| 单元 | `uv run pytest tests/unit/test_profiling_redaction.py -q` | 全绿 |
| 集成 | `uv run pytest tests/integration/test_profiling.py -q` | 全绿（含新增 2 条） |
| 配置契约 | `uv run pytest tests/unit/test_env_example.py -q` | 3 passed |
| 全量 | `uv run pytest -q` | 500 + 新增 |
| CI | PR 的 `lint` / `test` / `image` / `e2e` | 四个 success |

---

## 7. 风险与回滚

| 风险 | 缓解 |
| --- | --- |
| 漏判（PII 列没被识别） | 名字表 + 6 类取值模式 + 50% 比例；对外环境可切 `none` 全脱敏 |
| 误判（业务列被脱敏） | 裸 `name` 不入表；卡号需 Luhn；比例阈值；集成测试断言 `status`/`duration` 不受影响 |
| 模型失去样本导致选错列 | 保留 `null_ratio`/`distinct_count`/类型；warning 明确说明被脱敏 |
| 历史 stats 仍含原值 | 文档写明 + 提供 `none` 档重跑覆盖；不回填（做不到无源数据重算） |
| `raw` 档被误用 | 默认 `mask_sensitive`；文档标注 `raw` 仅限本地调试 |
| 回滚 | 纯代码 + 一个配置项；revert 即恢复旧行为，无迁移 |

---

## 8. Execute Log

| # | 动作 | 结果 |
| --- | --- | --- |
| 1 | 分支 `feat/m37-profiling-redaction` | 基于 `3e4d32d`（M36 证据提交） |
| 2 | `modules/connectors/redaction.py` | 名称词表 + 5 个多词短语 + 6 类取值模式（卡号过 Luhn，电话要求 `+` 或分隔符） |
| 3 | `ColumnProfile.sensitive` + `_profile_column` 脱敏 | 脱敏在构造 `ColumnProfile` 之前完成，DB 与工具返回值都已是脱敏结果 |
| 4 | 三档模式 | `Settings.profiling_sample_mode`（Literal）→ `bootstrap` 注入 `ProfilingService(mode=…)` |
| 5 | `.env.example` | 新增 `REPORTIFY_PROFILING_SAMPLE_MODE=mask_sensitive`（M34 契约测试通过） |
| 6 | 测试 | 单元 24 条 + 集成 2 条（复用 `events` 表） |
| 7 | 文档与台账 | 04 §5/§9/Q4、08 §11、codemap 风险项、backlog 删除 B4 |
| 8 | 全量验证 + PR + 四 job + squash | 见 §9 |

## 9. Verification Evidence

| 项 | 命令 / 操作 | 结果 |
| --- | --- | --- |
| 静态检查 | `uv run ruff check .` / `uv run ruff format --check .` | `All checks passed!` / `298 files already formatted` |
| 脱敏单元 | `uv run pytest tests/unit/test_profiling_redaction.py -q` | 24 passed |
| 配置契约 | `uv run pytest tests/unit/test_env_example.py -q` | 3 passed（新增配置项已同步） |
| 集成（真实 PG） | `uv run pytest tests/integration/test_profiling.py -q` | 3 passed（`none` 全脱敏、默认档不误伤、原有用例仍过） |
| 全量套件 | `uv run pytest -q` | `527 passed, 1 skipped, 10 deselected in 225.51s`（+27） |
| CI | PR #21（run `47625417253`，head `bddd1fb`） | 四个 job 全 success；`test`：`528 passed, 10 deselected in 168.43s`，覆盖率 `TOTAL 7573 951 87%`，门禁 `TOTAL 1078 96 91%`；`e2e`：`10 passed in 12.07s`；`lint` / `image` success |
| 合并 | PR #21 → squash | `9550e1b feat(m37): redact personal values from column profiles (#21)` |

## 10. Plan-Execution Diff

| 项 | 计划 | 实际 | 原因 |
| --- | --- | --- | --- |
| 多词名称 | 计划用单一 `SENSITIVE_TOKENS` | 拆成单 token + 短语两张表 | 分词后 `first_name` 变成两个 token，单表永远匹配不上——写测试时才发现 |
| 电话判定 | 计划「7 位以上数字 + 分隔符」 | 追加「无分隔符时必须带 `+`」 | 否则 16 位卡号即使 Luhn 不通过也会被电话规则捕获 |
| 日期误判 | 计划未考虑 | 增加 `DATE_LIKE` 短路 | `2026-12-06` 会被电话正则吃掉，整列 `created_at` 会被误脱敏 |
| 敏感数值列 | 计划只清空样本 | 同时置空 `min/max/mean/std` | 数值敏感列（如手机号存成 bigint）的极值同样是泄露 |
| 计划外 | —— | 同步删除 backlog B4、更新 codemap 风险项 | 台账规则要求完成后删除，并把风险项改成「已脱敏 + 历史 stats 需重跑」 |

## 11. Review Verdict

| 轴 | 检查项 | 结论 | 证据 |
| --- | --- | --- | --- |
| Axis-1 | 目标与验收（7 条） | PASS | §1 逐条对应 §9 |
| Axis-1 | 逐条验证 | PASS | 单元 24 + 集成 3 + 全量 527 |
| Axis-2 | Checklist（§5.4） | PASS | 8 项全勾 |
| Axis-2 | 偏差 | PASS | §10 五条，其中三条是测试暴露的真实缺陷 |
| Axis-3 | 安全 | PASS | 两条出站路径（控制台 stats / 模型工具返回）都已脱敏；默认安全档；`raw` 需显式开启 |
| Axis-3 | 正确性 | PASS | 名称不误伤 `column_name`；卡号需 Luhn；日期不误判为电话；比例阈值 50% |
| Axis-3 | 可维护性 | PASS | 识别是纯函数；三档模式经 `Literal` 约束；新增配置由 M34 契约测试强制同步 |
| Axis-3 | 未覆盖项 | PARTIAL | 历史 `column_metadata.stats` 不回填（无源数据可重算），全库 PII 扫描属 out of scope |

## 12. Gate

- 已合并：PR #21 → `9550e1b`（squash）。四个 job 全 success（run `47625417253`）。
- Phase 保持 `Review`，等待用户验收。
- 台账更新：B4 关闭。**剩余 13 项，已无安全项**；下一步候选为 B1（备份 runbook）与 B3（存储增长治理）。
- 已知遗留：M37 之前写入的 `column_metadata.stats` 可能仍含原值，文档与 codemap 都写明「用 `none` 档重跑覆盖」。
- 覆盖率变化：整体 `7573 / 951 / 87%`（新增 ~72 行代码，miss 仅 +5），门禁 `1078 / 96 / 91%`。
