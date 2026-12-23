# ADR-0035：主机服务 API v1（助手本体不依赖 QQ/DSH）

- 状态：Accepted（进程生命周期部分由 ADR-0036 修订）
- 日期：2026-12-23
- 相关：ADR-0006（主体 > 能力 > 场景）、ADR-0028/0029（表情包能力）

## 背景

助手是主机上持续成长的个体；QQ 只是当前接入的一个场景，DSH 插件（如 dsh-meme）也只是
另一个宿主的工具。不能让自我、记忆或表情能力寄居在某个场景/程序中。当前 Python 进程
虽然已有独立 SQLite、self/memory 和 OneBot 适配，但缺少一个**与 QQ/DSH 解耦的本机
服务接口**，其他场景只能通过 main 内部调用。

## 决策

1. 新增根模块 `host_service.py`，在默认 `127.0.0.1:18081` 提供本机 HTTP JSON API：
   - `GET  /host/v1/status`：服务、assistant_id、自我名、uptime、本机 scene_id、能力；
   - `GET  /host/v1/self`：读取 `assistant_id` 对应的自我档案；
   - `GET  /host/v1/memories?q=&limit=`：只读助手可分享记忆（不返回来源群）；
   - `GET  /host/v1/stickers?q=&limit=`：只读表情库检索（经 `feature_api` 提供者
     `host_stickers`，核心不 import `features`）；
   - `POST /host/v1/chat` `{text}`：本机主人对话，固定使用
     `HOST_SCENE_ID=-990000001` 的独立本机场景、`is_private=True,is_owner=True`，
     调用同一个 `agent.run_agent`。
2. 配置：`HOST_API_ENABLED=1`、`HOST_API_HOST=127.0.0.1`、`HOST_API_PORT=18081`、
   `HOST_API_TOKEN=`（可选的 `X-Host-Token` / `Authorization: Bearer`），
   `HOST_SCENE_ID` 为负数避免撞真实 QQ 群。
3. （已被 ADR-0036 修订）最初由 `main.py` 启动主机 API；现在主机 API 是独立的
   `host_service.py` 常驻进程，不随 main 重启而退出。
4. `main` 仍是 QQ 适配器所在进程；QQ 群/私聊目前仍在同一进程内运行。本阶段提供
   边界与可调用入口，不假装已完成全部场景的 HTTP 委托或发送能力迁移。
5. `tests/selftest_host_service.py` 覆盖鉴权、状态、自我、共享记忆、表情 provider、
   本机对话参数、缺 text 的保护；不联网。

## 不包含 / 限制

- （已由 ADR-0036 修订）主机服务现在是独立常驻进程（本地 start_host.bat/supervisor，
  云端 systemd）；QQ 适配器通过 API 委托核心仍待下一阶段。
- `/chat` 目前是纯文本本机对话；表情发送闸门/场景回执/媒体发送还未暴露到主机 API。
- `/memories` 只读共享记忆，不是任意全库管理接口；`/stickers` 不返回本地路径。
- 未设置 token 时仅绑定 loopback；如果改为非环回地址必须先设置 token。
- 尚未提供 DSH 适配器，也没有接入 dsh-meme；dsh-meme 仍只是场景外参考。
- 未改动 QQ 群/私聊的现有同步/触发/发送行为。
