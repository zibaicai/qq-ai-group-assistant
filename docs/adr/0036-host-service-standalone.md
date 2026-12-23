# ADR-0036：主机服务独立常驻进程（第二阶段）

- 状态：Accepted
- 日期：2026-12-23
- 相关：ADR-0035（主机服务 API v1）、ADR-0006（主体/能力/场景）

## 背景

ADR-0035 把主机 API 放进了 `main.py` 进程；QQ 的崩溃或重启会连带它，不是独立的
“主机上的助手服务”。本阶段把主机服务真正拆为独立常驻进程，并保证它与 QQ 主进程
可同时读写同一个 SQLite。

## 决策

1. `python host_service.py` 成为独立入口：
   - 自己写 `HOST_PID_FILE`（默认 `data/host_service.pid`，可通过 env 覆盖）；
   - 状态接口增加 `pid`；
   - 监听 `HOST_API_HOST:HOST_API_PORT`（默认 127.0.0.1:18081），收到 SIGTERM/中断时清理；
   - `HOST_API_ENABLED!=1` 时直接退出，不启动端口。
2. `main.py` **不再启动主机 API**；两者是独立进程。QQ 主进程仍然运行现有 QQ 适配器。
3. 本地生命周期：
   - 新增 `scripts/start_host.bat`：端口 18081 已占用则不重复启动；失败/退出循环 5s 重试；
     写 `logs/host_service.log`；stop 标记 `data/.stop_host`。
   - `start_all.bat` 增加第 4 步启动主机服务；
   - `supervisor.ps1` / `watch.ps1` 检查 18081，若没有 `start_host.bat` 循环则拉起它；
   - `_stop.ps1` 同时按 PID/18081 停止主机服务并写 stop 标记；`status.bat` 同时显示两端口状态。
4. 云端：新增 `scripts/xiaolanyu-host.service`（systemd，User=qqassistant，
   WorkingDirectory=/opt/qq-assistant，ExecStart=/usr/bin/python3 host_service.py，
   Restart=always，ReadWritePaths 与主服务一致）。部署时 `daemon-reload`、enable --now。
5. SQLite 跨进程：`store/db.py` 连接设置 `PRAGMA busy_timeout=10000`、
   `journal_mode=WAL`、`synchronous=NORMAL`，让两个进程可并发读，写锁等待而不是报
   `database is locked`。备份继续使用 sqlite3 backup API（能读 WAL 内容）。
6. 测试更新：`tests/selftest_host_service.py` 真正 spawn 独立 `host_service.py` 进程，
   验证随机端口、状态 pid、PID 文件、可终止；并断言连接处于 WAL 模式。测试用
   `HOST_PID_FILE` 临时文件，避免覆盖生产主机服务的 PID 文件。

## 当前边界 / 下一步

- QQ 适配器（`scene_group` / `scene_c2c` 与 main 的触发/发送）仍然同在 `main.py` 进程。
  （ADR-0037 已让 QQ 群/私聊的核心 agent 回复通过主机 `/scene/reply` 委托；触发、合并、
    发送、表情回复后处理仍在适配器，尚未全部 API 化。）
- 主机服务目前只提供 status/self/共享记忆/表情只读/本机对话；表情发送/媒体回执/场景
  注册尚未迁入主机 API。
- 两个进程共享同一个 SQLite，尚未使用进程间事件总线；不依赖双方内存缓存一致性。
- 本次不引入 dsh-meme 或 DSH 插件适配器。
