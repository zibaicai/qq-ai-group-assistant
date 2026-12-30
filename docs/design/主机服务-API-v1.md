# 主机服务 API v1

> 已实施：ADR-0035。目标是“助手本体在主机上独立，QQ/DSH 是场景接口”。

## 服务位置

- 默认地址：`http://127.0.0.1:18081`
- 启动：**独立进程** `python host_service.py`（`HOST_API_ENABLED=1`），不再由 `main.py`
  内嵌启动。本地用 `scripts/start_host.bat`、`start_all.bat`、`supervisor.ps1` / `watch.ps1`
  拉起；云端由 `scripts/xiaolanyu-host.service`（systemd）常驻。不要求 DSH 窗口或 QQ 在线。
- `main.py` 仍运行 QQ 适配器；主机服务退出或重启不会连带 QQ 进程。
- 鉴权：默认只绑定 loopback。设置 `HOST_API_TOKEN` 后每个请求带
  `X-Host-Token: <token>`（或 `Authorization: Bearer <token>`）。
- 对话场景：`HOST_SCENE_ID`（默认 `-990000001`），使用主人身份和私有场景，
  防止污染真实 QQ 群记忆。

## 端点

| 方法 | 路径 | 作用 |
|---|---|---|
| GET | `/host/v1/status` | 服务状态、assistant_id、名称、能力、本机 scene_id |
| GET | `/host/v1/self` | 助手当前自我档案 + `ledger`（成长账本校验状态与头哈希，供主人外部锚定） |
| GET | `/host/v1/memories?q=&limit=` | 可分享记忆只读检索；不返回来源群 |
| GET | `/host/v1/stickers?q=&limit=` | 表情库只读检索；经 `feature_api` 的 `host_stickers` 提供者 |
| GET | `/host/v1/scenes` | 查看已注册场景适配器元数据 |
| POST | `/host/v1/chat` | `{"text":"..."}`，可选 adapter_id/adapter_name/platform/capabilities 登记本机场景；调用同一个 `agent.run_agent` |
| POST | `/host/v1/scene/reply` | 场景适配器委托核心 agent + 群聊回复后处理；返回 text/history_text/actions/reply_id/mode |
| POST | `/host/v1/scene/ack` | 适配器回传已发送动作 id，触发主机 `on_sent` 回调 |
| POST | `/host/v1/scene/register` | 登记适配器 adapter_id/name/platform/capabilities/scenes |

示例：

```powershell
Invoke-RestMethod http://127.0.0.1:18081/host/v1/status
Invoke-RestMethod http://127.0.0.1:18081/host/v1/self
Invoke-RestMethod 'http://127.0.0.1:18081/host/v1/stickers?q=%E7%8C%AB'
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:18081/host/v1/chat `
  -ContentType 'application/json' -Body '{"text":"你今天怎么样？"}'
```

## 边界

- 这是**本机服务接口**，不是公网 API；不要把 `HOST_API_HOST` 改成 `0.0.0.0`
  而不设置 token。
- 主机服务与 main 通过同一个 SQLite 协作：`store/db.py` 使用 WAL + busy_timeout
  支持两个进程并发读写；PID 文件为 `data/host_service.pid`，可用 `HOST_PID_FILE` 覆盖。
- `/memories` 只读共享记忆；`/stickers` 只读列表，不暴露文件路径，也不绕过发送闸门。
- `/chat` 目前只做本机文本对话（走私有场景），表情发送/场景回执仍由 QQ 适配器的
  发送链路暂管。
- 第三、四阶段起，QQ 群/私聊的核心 agent 回复和群聊回复后处理（结构化媒体动作 + ACK）
  已由 `host_client` 委托 `/host/v1/scene/reply`；触发、合并、实际发送、安全清洗仍在
  QQ 适配器，尚未全部场景动作 API 化。
- 后续：场景注册/能力接口、媒体动作回执、DSH 薄适配器。

## 验证

`tests/selftest_host_service.py`
