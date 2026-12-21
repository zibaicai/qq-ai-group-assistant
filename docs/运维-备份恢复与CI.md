# 运维：备份恢复演练与 CI

> 日期：2026-12-21。以下为实际执行的只读演练结果（不切换现网 DB）。

## 备份位置

- 本地：`data/agent.db.pre-*.bak`（各次迁移前用 Copy-Item 生成）
- 云端：`/tmp/qq-assistant-agent.db.pre-*.bak`（当前保留 10 个）
- 云端主库：`/opt/qq-assistant/data/agent.db`；表情素材 `data/stickers/`（同日备份随 data）

## 本次恢复演练

把最新迁移前备份复制到临时路径，用标准库 sqlite3 打开并执行 `PRAGMA integrity_check`、
统计关键表；**没有覆盖正在使用的数据库**。

本地（`data/agent.db.pre-sticker-candidates.bak` 复制到临时文件）：

- `PRAGMA integrity_check` → `ok`
- messages 186、group_log 4624、facts 4、image_index 937
- C 盘可用约 280.6 GB

云端（`/tmp/qq-assistant-agent.db.pre-sticker-candidates.bak` → `/tmp/qq-restore-drill.db`，测后删除）：

- 备份大小 9.7 MB
- `PRAGMA integrity_check` → `ok`
- messages 442、group_log 8800、facts 15、image_index 1914、diaries 6
- `/` 已用 5.7G / 40G（15%），可用 32G；`/opt/qq-assistant/data` 9.7M

## 真恢复步骤（需要停机窗口时）

1. 先再次备份当前库；
2. `systemctl stop qq-assistant`（本地停 `main.py`）；
3. 把选定备份复制为 `data/agent.db`，确认权限 `qqassistant:qqassistant`、.env 权限 600；
4. `systemctl start qq-assistant`；本地 `scripts\start.bat`；
5. 验证 `/health` 与关键表计数（见 `ARCHITECTURE.md` 的 /health 说明）。

## CI

- `.github/workflows/tests.yml`：push/PR 触发，Python 3.11 / 3.12 matrix，
  运行 `python run_tests.py` 与 `python lint_imports.py`。
- 无第三方依赖；工作流目前尚未在 GitHub 上实际跑过（待 push 后查看 Actions 结果）。
