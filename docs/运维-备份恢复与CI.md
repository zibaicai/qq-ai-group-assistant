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
- 无第三方依赖。workflow 提供测试用 dummy 环境（DEEPSEEK_API_KEY、OWNER_IDS、OWNER_ADDRESS），
  避免全新检出没有 `.env` 时工具图/主人称呼测试与生产配置不一致。

## 2026-12-21 云端全量自检与 CI 首次运行

- 云端此前只做增量 tar 覆盖，仅 33 个测试且根目录遗留 22 个旧 `selftest_*.py`，导致自检失败；
  已全量同步源码/测试、清理旧根目录 selftest 后，云端 `python3 run_tests.py` 通过：
  **50 个自检 + 架构检查，失败 0 项**。
- 首次 GitHub Actions（run 50816537113，commit ecf894c）Python 3.11/3.12 都因全新检出
  缺少 `.env` 测试依赖失败；已让测试不再依赖当前日期/现网数据和固定 bot 昵称，并在 workflow
  中注入测试用 dummy 配置。
- 后续 CI 仍因全新检出没有 gitignored 的可选本机设定 `persona_local.py` 而在 lint
  A3/A4 误报（`persona.py` 的可选导入）。已在 lint 中把 `persona_local` 作为可选本地模块
  （A3 允许、A4 豁免不存在），并加回归断言。
- **CI 最终通过**：run 50824652787（commit 6152d61）在 Python 3.11 与 3.12 两个 job 均成功
  （`python run_tests.py` 50 个自检 + 架构检查，随后 `python lint_imports.py`）。
