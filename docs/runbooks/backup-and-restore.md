# 备份与恢复 Runbook

> 适用范围：Reportify 单实例部署（PostgreSQL + `workspace/` + `reports/`）。
> 脚本：`scripts/backup.py`、`scripts/restore.py`；边界与决策见
> `mydocs/specs/2026-12-06_16-45_Reportify-M38-Backup-Restore.md`。
> 最后演练：2026-12-06（M38），记录见本文末。

---

## 1. 备份什么，不备份什么

| 内容 | 是否备份 | 说明 |
| --- | --- | --- |
| PostgreSQL 数据（`public` schema 全部业务表） | 是 | 逐表 `COPY ... FORMAT csv`，显式 `NULL '\N'` 标记 |
| schema 结构 | **不备份** | 由 Alembic 迁移链负责（12 条迁移，可逆，CI 有往返测试） |
| `workspace/`（SKILL.md、模板等） | 是 | 打成 `files.tar.gz` |
| `reports/`（HTML / PDF 产物） | 是 | 同上 |
| `.env` / 密钥 | **不备份** | 密钥由部署方保管；备份里只有 `secret` 表的密文 |

**RPO = 上次备份时间**，**RTO ≈ 备份大小 / 恢复吞吐**（本机量级：20 表 8 行约 1 秒）。
本方案**不是** PITR：没有 WAL 归档，无法恢复到「任意时刻」。

---

## 2. 前置条件

- 运行备份的账号需要能读全部业务表；运行恢复的账号需要是这些表的 **owner**（通常是执行迁移的同一个角色）。
- 目标库必须已经迁移到备份记录的 Alembic revision（见 §5 第 3 步）。
- 不需要安装 `pg_dump`：脚本只用 Python + `asyncpg`。

---

## 3. 备份

```bash
# 默认读 REPORTIFY_DATABASE_URL；保留最近 7 份
uv run python -m scripts.backup --out backups --keep 7

# 只看计划，不落盘
uv run python -m scripts.backup --out backups --dry-run

# 只备份数据库，跳过 workspace/reports
uv run python -m scripts.backup --out backups --skip-files
```

输出：

```text
backup: backups/reportify-20261206-081420 · revision 0012 · 20 tables · 8 rows · files 207 bytes
```

目录结构：

```text
backups/reportify-20261206-081420/
  manifest.json        # 每张表的行数与 sha256、Alembic revision、文件归档哈希
  db/<table>.csv       # 逐表数据
  files.tar.gz         # workspace/ + reports/
```

建议频率：**每天一次**（`cron` 或 Windows 计划任务），保留 7–30 份，具体取决于库大小。
备份目录按**生产数据**对待：权限与数据库同级，不要放进公开的静态目录。

---

## 4. 恢复

恢复分三步，**先校验再动手**：

```bash
# 1) 校验备份完整性（不连数据库、不写任何东西）
uv run python -m scripts.restore backups/reportify-20261206-081420 --verify-only

# 2) 准备目标库：建空库并迁移到备份对应的 revision
export REPORTIFY_DATABASE_URL=postgresql+asyncpg://user:pass@host:5432/reportify
uv run alembic upgrade head

# 3) 恢复（必须 --yes；目标库非空时再加 --force）
uv run python -m scripts.restore backups/reportify-20261206-081420 --yes \
  --files-root /srv/reportify
```

`--files-root` 决定 `workspace/` 与 `reports/` 解包到哪里（默认当前目录）。

脚本会按顺序做这些检查，任何一步不通过都**在写入前**中止：

| 检查 | 不通过时的行为 |
| --- | --- |
| `manifest.json` 存在且结构正确 | 退出码 2，打印缺哪个字段 |
| 每个 CSV 与归档的 sha256 与本机记录一致 | 退出码 2，点名哪个文件损坏 |
| 目标库的 Alembic revision 与备份一致 | 退出码 2，提示先 `alembic upgrade head` |
| 目标库非空且未加 `--force` | 退出码 2，打印已有行数 |
| 备份里的表在目标 schema 中都存在 | 退出码 2，列出缺失表 |
| 恢复后逐表行数与 revision 一致 | 退出码 2，列出不一致的表 |

**为什么恢复时要临时关闭约束触发器**：报表 schema 不是 DAG——`analysis_task` 自引用，
`task_run` / `report_ref` / `message` / `dataset_snapshot` 互相引用，不存在拓扑序。
脚本对涉及的表执行 `ALTER TABLE ... DISABLE TRIGGER ALL` → `COPY` → `ENABLE TRIGGER ALL`，
这需要表 owner 权限（不需要超级用户）。中途失败时 `finally` 仍会重新启用触发器。

**为什么恢复后要重置序列**：`COPY` 不推进 sequence，不重置的话恢复后第一次插入会撞主键。
脚本对每个 `nextval` 默认值列执行 `setval(seq, max(col)+1, false)`。

---

## 5. 演练记录（2026-12-06，M38）

| 步骤 | 命令 | 结果 |
| --- | --- | --- |
| 备份 | `python -m scripts.backup --out %TEMP%/reportify-backup-drill --keep 2` | `revision 0012 · 20 tables · 8 rows · files 207 bytes` |
| 完整性校验 | `python -m scripts.restore <dir> --verify-only` | `intact · revision 0012 · 20 tables · 8 rows` |
| 建空库并迁移 | `CREATE DATABASE reportify_cli_probe` + `alembic upgrade head` | 12 条迁移执行到 `0012` |
| 恢复 | `python -m scripts.restore <dir> --yes` | `restore: … 20 tables · 8 rows verified` |
| 交叉核对 | `SELECT count(*) FROM data_source / secret` | `4 / 4`（与备份时一致） |
| 自动化 | `pytest tests/integration/test_backup_restore.py -q` | 4 passed（含真实「备份→空库→迁移→恢复→逐表比对」） |

---

## 6. 故障处置

| 现象 | 含义 | 处理 |
| --- | --- | --- |
| `error: backup is damaged … checksum mismatch: <table>` | 备份文件被改过或磁盘损坏 | 换更早的一份备份；不要强改 manifest |
| `schema mismatch: target is at 0011, backup was taken at 0012` | 目标库迁移版本与备份不一致 | 先 `alembic upgrade head`（或恢复到匹配版本的备份） |
| `target already holds N rows … pass --force` | 目标库不空 | 确认要覆盖后加 `--force`，或换一个空库 |
| `tables missing from the target schema` | 迁移没跑完 / 跑错库 | 检查 `REPORTIFY_DATABASE_URL` 与 `alembic_version` |
| `ALTER TABLE … DISABLE TRIGGER` 权限错误 | 执行恢复的角色不是表 owner | 用执行迁移的同一角色恢复 |
| 恢复后插入撞主键 | 序列未重置（不该发生） | 手工 `setval`，并把该表数据补进 `test_backup_restore.py` |

---

## 7. 已知限制

- 没有 PITR / WAL 归档：只能回到「上一次备份」。
- 备份未加密、未上传对象存储：依赖文件系统权限与运维习惯。
- 大库（百万行级）恢复时间随数据量线性增长；`COPY` 是流式的，但仍建议在维护窗口执行。
- 跨 PostgreSQL 大版本恢复不保证：schema 由迁移链负责，数据按 CSV 载入。

---

## 8. 定时备份示例

Linux（cron，每天 03:15）：

```cron
15 3 * * * cd /srv/reportify && /usr/local/bin/uv run python -m scripts.backup --out /var/backups/reportify --keep 14 >> /var/log/reportify-backup.log 2>&1
```

Windows（计划任务，每天 03:15）：

```powershell
schtasks /Create /SC DAILY /ST 03:15 /TN "Reportify backup" /TR "cd C:\reportify && uv run python -m scripts.backup --out D:\backups\reportify --keep 14"
```
