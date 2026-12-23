# 场景媒体动作与 ACK

> 第四阶段（ADR-0038）：群聊回复后处理、表情包回复钩子和动作回执已迁入主机。

## 流程

```text
QQ 群 flush
  → host_client.run_agent(...)  → POST /host/v1/scene/reply
       主机：agent.run_agent + feature_api.process_reply（群聊）
       返回 text/history_text/actions[{id,kind,path,log_text,log_kind,meta}]/reply_id
  → 适配器：safety.sanitize_reply、发送文字、发送图片动作
  → 每个动作发送成功后收集 id
  → host_client.ack_scene(reply_id, sent_action_ids)
       → POST /host/v1/scene/ack → 主机调用对应 ReplyAction.on_sent()
  → 适配器写 group_log / on_handled / 历史
```

- 本地路径（`HOST_DELEGATE=0`）或主机不可达回退：仍由适配器本地调用
  `feature_api.process_reply`，行为与之前一致。
- 主机在 `/scene/reply` 返回前不会调用 `on_sent`；发送失败的动作不回传 id，因此不会
  触发发送记录/回调。
- 私聊 c2c 不做群聊回复后处理，仍返回纯文字。

## 动作字段

| 字段 | 说明 |
|---|---|
| `id` | 动作 token，用于 ACK |
| `kind` | 目前是 `image` |
| `path` | 主机本地绝对路径（当前同机适配器读取；远程适配器需改为媒体协议） |
| `log_text` / `log_kind` | 适配器发送成功后写 group_log 用 |
| `meta` | 附加信息，如 `{id: sticker_id, tag}` |

## 回执语义

- `reply_id` 对应主机内存里的 `{action_id: ReplyAction}` 表；TTL 300s。
- ACK 只触发 `sent_action_ids` 中存在的回调；重复 ACK 或未知 reply_id 返回 handled 0。
- 主机重启导致 pending 丢失时回调不执行（不影响已发消息）。
- `host_service` 的 `/chat` / `/scene/reply` / `/scene/ack` 共用同一 host 进程本地接口
  和 `HOST_API_TOKEN` 鉴权。

## 验证

`tests/selftest_host_delegate.py` 覆盖动作序列化、ACK 幂等、动作发送与 scene_group
委托路径；`tests/selftest_host_service.py` 覆盖场景端点与 caps。
