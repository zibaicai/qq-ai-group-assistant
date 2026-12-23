# 主机服务 API v1

> 已实施：ADR-0035。目标是“助手本体在主机上独立，QQ/DSH 是场景接口”。

## 服务位置

- 默认地址：`http://127.0.0.1:18081`
- 启动：`main.py` 启动时自动创建（`HOST_API_ENABLED=1`），与 18080 的 OneBot HTTP
  并行；不要求 DSH 窗口或 QQ 在线。
- 鉴权：默认只绑定 loopback。设置 `HOST_API_TOKEN` 后每个请求带
  `X-Host-Token: <token>`（或 `Authorization: Bearer <token>`）。
- 对话场景：`HOST_SCENE_ID`（默认 `-990000001`），使用主人身份和私有场景，
  防止污染真实 QQ 群记忆。

## 端点

| 方法 | 路径 | 作用 |
|---|---|---|
| GET | `/host/v1/status` | 服务状态、assistant_id、名称、能力、本机 scene_id |
| GET | `/host/v1/self` | 助手自我档案（`self_profile`） |
| GET | `/host/v1/memories?q=&limit=` | 可分享记忆只读检索；不返回来源群 |
| GET | `/host/v1/stickers?q=&limit=` | 表情库只读检索；经 `feature_api` 的 `host_stickers` 提供者 |
| POST | `/host/v1/chat` | `{"text":"..."}`，调用同一个 `agent.run_agent` |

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
- `/memories` 只读共享记忆；`/stickers` 只读列表，不暴露文件路径，也不绕过发送闸门。
- `/chat` 目前只做本机文本对话（走私有场景），表情发送/场景回执仍由 QQ 适配器的
  发送链路暂管。
- 还没有拆成独立 daemon，也还没有让 QQ 适配器全部改走 HTTP；这是第一阶段边界。
- 后续：QQ 适配器委托本机服务、场景注册/能力接口、DSH 薄适配器、媒体动作回执。

## 验证

`tests/selftest_host_service.py`
