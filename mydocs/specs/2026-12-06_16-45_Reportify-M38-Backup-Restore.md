# Reportify M38 · 备份与恢复 — Spec

> 层级：Ops Spec（数据保护）
> 依据：`docs/architecture/09-engineering.md` §6、`01-system-overview.md` Q2、`mydocs/backlog.md` B1。
> 前置：B1 是台账里最后一项「影响能不能恢复」的缺口——09 §6 只有一句
> 「PostgreSQL 逻辑备份 + workspace/ 与 reports/ 目录」，没有脚本、没有演练、没有校验。

---

## 0. 状态

| 字段 | 值 |
| --- | --- |
| Phase | `Review` |
| Status | `IMPLEMENTED`（等待用户验收） |
| Approval | 用户 2026-12-06「继续」（沿用 M34 之后的连续推进授权） |
| 任务单元 | 逻辑备份脚本 + 恢复脚本 + 校验清单 + runbook + 真实恢复演练测试 |
| 不包含 | PITR / WAL 归档、对象存储上传、跨版本升级迁移、定时备份调度 |

**Done Contract**：`python -m scripts.backup` 能产出自校验的备份目录；`python -m scripts.restore`
能把它恢复到一个空库并通过行数与 Alembic revision 校验；集成测试在真实 PostgreSQL 上跑通
「备份 → 空库 → 恢复 → 校验」全链路；runbook 记录本次演练的实际数字。

---

## 1. 目标与验收

1. **`scripts/backup.py`**：
   - 输出 `backups/reportify-<UTC 时间戳>/`，内含 `db/<table>.csv`、`files.tar.gz`、`manifest.json`；
   - 数据用 `COPY (SELECT * FROM t) TO STDOUT WITH (FORMAT csv, HEADER, NULL '\N')`——
     显式 NULL 标记，避免「空字符串」与 `NULL` 混淆（已实测：`1,\N,,"x,y"` 往返正确）；
   - `manifest.json` 记录：创建时间、Alembic revision、每张表的行数与 sha256、文件归档的 sha256、总字节数；
   - `--keep N`（默认 7）按目录名排序保留最新 N 份，其余删除；
   - `--dry-run` 只打印计划不落盘。
2. **`scripts/restore.py`**：
   - 默认拒绝执行：必须 `--yes`；目标库已有数据时必须 `--force`；
   - 恢复前**先校验** manifest 里每个文件的 sha256，任一不符立即中止；
   - 按外键拓扑序（父表先）`COPY ... FROM STDIN`；不依赖 `session_replication_role`（普通角色也能用）；
   - 恢复后重置自增序列（`setval(..., max(id)+1, false)`），否则下一次插入会撞主键；
   - 恢复后逐表比对行数、比对 Alembic revision，任何不符以非零码退出；
   - `--verify-only` 只校验不写入；`--skip-files` 跳过 workspace/reports 归档。
3. **文件归档**：`workspace/` 与 `reports/` 打成 tar.gz；解包时逐路径校验，拒绝绝对路径与 `..` 穿越。
4. **runbook**：`docs/runbooks/backup-and-restore.md`——范围、频率、保留、备份步骤、恢复步骤、
   校验清单、故障处置、已知限制，附本次真实演练的命令与结果。
5. **测试**：单元（manifest 校验、篡改检测、路径穿越、保留策略、拓扑排序）+ 集成
   （真实 PG 上「备份 → 建空库 → 迁移 → 恢复 → 行数/revision 一致」）。
6. **文档与台账**：09 §6、01 Q2 结论更新，backlog 删除 B1，README/09 指向 runbook。
7. `ruff` / 全量 `pytest` 全绿；PR 四个 job 全绿后合并。

---

## 2. In / Out of Scope

**In**：逻辑备份/恢复脚本、manifest 校验、序列重置、文件归档与安全解包、runbook、单元 + 集成测试、文档台账。

**Out**：
- PITR / WAL 归档 / 流复制（需要托管的 PG 或专门的备份基础设施）。
- 备份上传到对象存储、加密（当前依赖文件系统权限；加密留待有密钥管理方案时）。
- 跨大版本 PostgreSQL 迁移（Alembic 迁移链负责 schema，不保证跨版本数据兼容）。
- 自动定时备份：调度器是业务调度，不与运维备份混用；用 cron / 外部计划任务调用脚本即可。

---

## 3. 现状（Research）

| 事实 | 证据 |
| --- | --- |
| 09 §6 只有一句备份说明，无脚本无演练 | `docs/architecture/09-engineering.md` §6 |
| 01 Q2 把「备份策略」挂在 `reports_dir` 问题上 | `01-system-overview.md` Open Questions |
| 台账 B1 仍开着，触发条件是「首次真实部署或首次数据丢失事故前」 | `mydocs/backlog.md` |
| 宿主机（Windows）没有 `pg_dump`，DB 在容器里 | 本机 `docker ps`：`reportify-postgres-1` |
| CI 的 `test` job 只有 `postgres:16` service，不保证装了客户端 | `.github/workflows/ci.yml` |
| 迁移链 12 条全部可逆，且已有往返测试 | `tests/integration/test_migration_roundtrip.py` |
| asyncpg 0.32 的 `copy_from_query` / `copy_to_table` 支持 `format="csv"`、`header`、`null` | 本地实测：`1,\N,,"x,y"` 往返后 `None / '' / 'x,y'` 均正确 |

**结论**：不依赖 `pg_dump`。schema 由 Alembic 迁移链负责（已可逆、已测），数据由 `COPY` CSV 负责——
任何有 Python 与 asyncpg 的地方都能跑，Windows 宿主机、CI、slim 镜像一致。

---

## 4. 方案

### 4.1 备份布局

```text
backups/reportify-20261206-081500/
  manifest.json
  db/
    conversation.csv
    message.csv
    task_run.csv
    ...
  files.tar.gz          # workspace/ + reports/
```

`manifest.json`：

```json
{
  "format": 1,
  "created_at": "2026-12-06T08:15:00+00:00",
  "alembic_revision": "0012",
  "tables": {"conversation": {"rows": 3, "bytes": 412, "sha256": "..."}},
  "files": {"name": "files.tar.gz", "bytes": 2048, "sha256": "..."},
  "app_env": "dev"
}
```

### 4.2 恢复流程

```text
校验 manifest → 校验 sha256 → 检查目标库（非空需 --force）
→ 按 FK 拓扑序 TRUNCATE/COPY 载入 → 重置序列 → 比对行数与 revision → 解包文件
```

- **为什么要重置序列**：`COPY` 不会推进 sequence，不重置则恢复后第一次插入会撞主键。
- **为什么不用 `session_replication_role=replica`**：那是超级用户能力，普通应用角色没有；
  用拓扑序加载同样能避免外键违例，且不需要提权。
- **为什么先校验再写**：备份文件损坏时，最大的风险是「用坏备份覆盖了唯一的好库」。

### 4.3 安全

| 风险 | 措施 |
| --- | --- |
| 误覆盖生产库 | 默认要求 `--yes`；目标非空需 `--force`；`--verify-only` 可先空跑 |
| 备份被篡改 | manifest 内逐文件 sha256，恢复前校验 |
| tar 解包路径穿越 | 逐成员检查：拒绝绝对路径、`..`、以及解析后不在目标根内 |
| 备份含敏感数据 | 备份目录与 DB 同级权限；文档注明「备份文件按生产数据对待」 |

### 4.4 文档与台账

| 位置 | 改动 |
| --- | --- |
| `docs/runbooks/backup-and-restore.md` | 新增 runbook（含演练记录） |
| `09-engineering.md` §6 | 备份行改为指向 runbook 与脚本 |
| `01-system-overview.md` Q2 | 备份部分从 Backlog 改为结论（M38） |
| `mydocs/backlog.md` | 删除 B1 |
| `mydocs/codemap/` | Validation / Entry 索引补 runbook 与脚本 |

---

## 5. Plan

| # | 步骤 | 产出 | 检查点 |
| --- | --- | --- | --- |
| 1 | 落盘本 Spec | 本文件 | 用户「继续」授权 |
| 2 | `scripts/backup.py` | 备份目录 + manifest | 本地对容器 DB 跑通 |
| 3 | `scripts/restore.py` | 恢复 + 校验 | 空库恢复后行数一致 |
| 4 | `scripts/backup_lib.py`（共享） | manifest 读写、哈希、拓扑序、安全解包 | 纯函数可单测 |
| 5 | 单元测试 | `test_backup_lib.py` | 篡改/穿越/保留/排序 |
| 6 | 集成测试 | `test_backup_restore.py` | 真实 PG 全链路 |
| 7 | runbook + 文档台账 | runbook、09、01、backlog、codemap | 演练数字写入 |
| 8 | 全量验证 + PR + 四 job + squash | 合并 | CI 全绿 |

### 5.4 Checklist

- [ ] 备份目录可自校验（manifest + sha256）
- [ ] `NULL` 与空字符串不混淆
- [ ] 恢复拒绝无 `--yes`、拒绝非空库（除 `--force`）
- [ ] 恢复前校验失败立即中止
- [ ] 序列已重置（恢复后插入不撞主键）
- [ ] 文件解包拒绝路径穿越
- [ ] 集成测试证明 row count 与 revision 一致
- [ ] B1 已从 backlog 删除

---

## 6. 验证方式

| 项 | 命令 | 期望 |
| --- | --- | --- |
| 静态 | `uv run ruff check .` / `uv run ruff format --check .` | 通过 |
| 单元 | `uv run pytest tests/unit/test_backup_lib.py -q` | 全绿 |
| 集成 | `uv run pytest tests/integration/test_backup_restore.py -q` | 全绿（真实 PG） |
| 手工演练 | `uv run python -m scripts.backup --out …` → `restore --yes` | 行数与 revision 一致 |
| 全量 | `uv run pytest -q` | 527 + 新增 |
| CI | PR 的 `lint` / `test` / `image` / `e2e` | 四个 success |

---

## 7. 风险与回滚

| 风险 | 缓解 |
| --- | --- |
| 备份慢/占空间（逐表 CSV） | 单表流式写出；manifest 记录体积；runbook 给出量级估算与保留策略 |
| 恢复顺序错导致外键违例 | FK 拓扑排序 + 集成测试覆盖有外键的库 |
| 序列未重置导致主键冲突 | 恢复后统一 `setval`；单测 + 集成验证 |
| 大表恢复时间长 | 逐表 COPY 流式；runbook 注明可按表分批 |
| 误以为这是 PITR | runbook 明确「RPO = 上次备份时间」，PITR 属 out of scope |
| 回滚 | 纯新增脚本与文档；revert 即移除，不影响运行时 |

---

## 8. Execute Log

| # | 动作 | 结果 |
| --- | --- | --- |
| 1 | 分支 `feat/m38-backup-restore` | 基于 `6b6898c`（M37 证据提交） |
| 2 | `scripts/backup_lib.py` | manifest 读写/校验、sha256、保留策略、安全解包 |
| 3 | `scripts/backup.py` | 逐表 `COPY` CSV（`NULL '\N'`）+ `files.tar.gz` + manifest + 保留裁剪 |
| 4 | `scripts/restore.py` | 校验 → 空库/`--force` 守卫 → 关约束触发器 → `COPY` → 重置序列 → 行数/revision 比对 |
| 5 | 单元测试 | `test_backup_lib.py` 14 条（篡改/缺失/穿越/保留/命名/DSN） |
| 6 | 集成测试 | `test_backup_restore.py` 4 条（真实 PG 全链路 + 三道守卫） |
| 7 | runbook | `docs/runbooks/backup-and-restore.md`，含本次演练数字 |
| 8 | 文档台账 | 09 §6、01 Q2、backlog 删除 B1、codemap 入口与验证、README 索引 |
| 9 | 全量验证 + PR + 四 job + squash | 见 §9 |

## 9. Verification Evidence

| 项 | 命令 / 操作 | 结果 |
| --- | --- | --- |
| 静态检查 | `uv run ruff check .` / `uv run ruff format --check .` | `All checks passed!` / `305 files already formatted` |
| 单元 | `uv run pytest tests/unit/test_backup_lib.py -q` | 14 passed |
| 集成（真实 PG） | `uv run pytest tests/integration/test_backup_restore.py -q` | 4 passed |
| 手工备份 | `uv run python -m scripts.backup --out %TEMP%/reportify-backup-drill --keep 2` | `revision 0012 · 20 tables · 8 rows · files 207 bytes` |
| 完整性校验 | `uv run python -m scripts.restore <dir> --verify-only` | `intact · revision 0012 · 20 tables · 8 rows` |
| 手工恢复 | 建空库 → `alembic upgrade head` → `restore --yes` | `20 tables · 8 rows verified`；探针库 `data_source`/`secret` 各 4 行，revision `0012` |
| 全量套件 | `uv run pytest -q` | `545 passed, 1 skipped, 10 deselected in 229.07s`（+18） |
| CI | PR #22（run `47627134017`，head `2388c77`） | 四个 job 全 success；`test`：`546 passed, 10 deselected in 173.78s`；`e2e`：`10 passed in 14.17s`；`lint` / `image` success |
| 合并 | PR #22 → squash | `c7a7cdd feat(m38): add a verified logical backup and restore drill (#22)` |

## 10. Plan-Execution Diff

| 项 | 计划 | 实际 | 原因 |
| --- | --- | --- | --- |
| 加载顺序 | 按外键拓扑序 | 关闭约束触发器后按名字顺序 | 真实 schema 不是 DAG：`analysis_task` 自引用，`task_run`/`report_ref`/`message`/`dataset_snapshot` 互相引用，拓扑序不存在（第一版实现直接抛错） |
| 权限假设 | 计划用 `session_replication_role=replica` | 改用 `ALTER TABLE ... DISABLE TRIGGER ALL` | 前者要超级用户，后者只要表 owner，而恢复方本来就是执行迁移的角色 |
| `--verify-only` | 计划也要求 `--yes` | 不要求 | 它不写任何东西，要求确认是无意义的摩擦；手工演练时发现 |
| `table_order` | 计划用于恢复 | 保留为通用工具但恢复不用 | 真实 schema 有环；函数保留给将来的无环场景，docstring 写明原因 |
| 计划外 | —— | 探针库手工演练（CLI 级） | 集成测试用的是函数级调用，另做一次 CLI 演练才能证明入口本身可用 |

## 11. Review Verdict

| 轴 | 检查项 | 结论 | 证据 |
| --- | --- | --- | --- |
| Axis-1 | 目标与验收（7 条） | PASS | §1 逐条对应 §9 |
| Axis-1 | 逐条验证 | PASS | 单元 14 + 集成 4 + CLI 演练 + 全量 545 |
| Axis-2 | Checklist（§5.4） | PASS | 8 项全勾 |
| Axis-2 | 偏差 | PASS | §10 五条，其中两条是真实 schema 逼出来的修正 |
| Axis-3 | 安全 | PASS | `--yes` + 非空需 `--force` + 先校验后写 + 解包防穿越；备份按生产数据对待 |
| Axis-3 | 正确性 | PASS | NULL 与空串不混淆；序列重置；行数与 revision 双向比对；触发器在 `finally` 恢复 |
| Axis-3 | 可维护性 | PASS | 纯逻辑集中在 `backup_lib.py`，脚本只做编排；runbook 记录演练与故障处置 |
| Axis-3 | 未覆盖项 | PARTIAL | PITR/WAL、备份加密与对象存储、跨大版本恢复——均为 out of scope 并在 runbook 注明 |

## 12. Gate

- 已合并：PR #22 → `c7a7cdd`（squash）。四个 job 全 success（run `47627134017`）。
- Phase 保持 `Review`，等待用户验收。
- 台账更新：**B1 关闭，剩余 12 项，全部非阻塞**（B3 存储增长、B5–B15 功能与能力类）。
- 已知限制：RPO = 上次备份时间；备份未加密、未上传对象存储；恢复需要表 owner 权限。
- 备注：本次合并后 `git fetch` 一度因网络问题失败（`github.com:443` 连接被重置），
  本地 `main` 通过重试同步到 `c7a7cdd`；证据提交随后补上。
