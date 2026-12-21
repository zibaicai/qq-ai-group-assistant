# QQ 官方 C2C 私聊设计

> 状态：已实施（2026-12-21）；决策记录见 [ADR-0005](../adr/0005-private-chat-c2c.md)。

## 范围

- 支持 QQ 官方机器人（`TRANSPORT=qqofficial`）的 `C2C_MESSAGE_CREATE`。
- OneBot 私聊未启用；频道私信、群临时会话也不在范围。
- v1 面向主人/白名单用户，不做“所有人可私聊”的开放模式。

## 入口与身份

| 事件 | chat_type | at_me | external_id | group_key |
|---|---|---|---|---|
| `GROUP_AT_MESSAGE_CREATE` | group | true | `author.member_openid` | `group_openid` |
| `GROUP_MESSAGE_CREATE` | group | 由正文 @ 决定 | `author.member_openid` | `group_openid` |
| `C2C_MESSAGE_CREATE` | c2c | **true（直达）** | `author.user_openid` | `c2c:<user_openid>` |

- `Event.is_private` 为 `chat_type == "c2c"`。
- 私聊内部 `group_id` 是 `c2c:` 字符串的稳定哈希，仅作会话/消息存储桶，不具备群语义。
- 私聊身份与群内身份分开记录：同一个人可能在群是 `member_openid`、私聊是
  `user_openid`，不能假设相等；跨场景关联走身份认领/映射，不做自动合并。

## 访问策略

```ini
# .env（云端）
C2C_ENABLED=1
# 允许私聊的 user_openid，逗号分隔；已映射到主人 QQ 的 uid 自动允许
C2C_ALLOW_FROM=
```

- 真实部署必须在 `C2C_ALLOW_FROM` 填入合法的 user_openid，或先用认领流程把
  该私聊身份绑定到主人 QQ；空名单下所有人都被拒绝。
- 未授权/关闭时：记录日志，回复固定文案“私聊暂未开放。”，不进入模型。
- 白名单判断使用 `Event.external_id`（C2C 已解析为 user_openid）或 `Event.user_id`。

## 消息流程

1. `main.on_event` 解析事件。
2. `_is_duplicate_event` 按 `platform:chat_type:message_id` 去重（TTL 300 秒）。
3. 私聊 → `_handle_private_event`：空文本且无图丢弃；授权后进入
   `_private_pending`，用 `MERGE_WINDOW_SEC` 合并短时间内的多条消息。
4. `_flush_private`：
   - `agent.run_agent(..., is_private=True)`，返回 `AgentReply`；
   - `safety.sanitize_reply`；
   - 保存私聊 assistant 历史（`store.add_message`）；
   - `transport.send(group_key, reply, reply_to=msg_id)`，失败重试一次；
   - **不写** `group_log`、**不调用** feature hooks、不触发主动发言。
5. 私聊回复不使用 feature 回复后处理/表情包动作；表情和图片回复后续作为功能扩展。

## 上下文与工具

- `agent.build_messages(..., is_private=True)`：
  - 注入：规则、人格、称呼安全规则、用户级事实、私聊最近消息；
  - 跳过：群背景、群级事实、群关系、成员卡、群梗、群情、主人群档案；
  - `feature_api` 注册的所有注入块在 `ctx.is_private` 时自动跳过；
  - system 末尾加“当前场景：私聊”说明。
- `agent.run_agent` 使用 `ToolContext(is_private=True)`，并向注册表请求
  `("private",)` scope。
- group-only 工具：`group_info`、`member_info`、`set_address`、`set_bot_alias`、
  `sticker_admin`、`view_image`、`record_correction`。
- 私聊可用：`web_search`、`web_fetch`、`write_note`、`search_history`、
  `recall_memory`、`remember`（只能 user scope）。
- `recall_memory` 私聊不能按 `who` 查别人（群名册在私聊不可用）。

## 日志

- `[c2c] 收到私聊 ...` / `[c2c] 处理 N 条 ...` / `[c2c] 已回复 ...`
- `[c2c] 未授权私聊 ...`（不打印正文）
- `[c2c] 处理异常：...` / 发送失败日志。
- 群聊日志保持 `[debug] ...`、`group=... 处理 ...` 原样。

## 测试

`tests/selftest_private_chat.py` 覆盖：

1. C2C 解析的 `chat_type`、`at_me`、`user_openid` 与群聊作者字段分离；
2. `C2C_ENABLED` / `C2C_ALLOW_FROM` 访问策略；
3. message id 去重；
4. `on_event` 的私聊路由；
5. 私聊上下文不含群级块、工具 scope 与 runner 拒绝群工具；
6. `_flush_private` 不写群日志/不触发群功能、保存私聊历史并发送到 C2C。

## 后续可选项（未实施）

- 私聊用户级长期记忆是否与群共享（当前隔离）；
- 私聊图片/表情包、频道路由、配对/开放 DM 策略；
- 主人身份认领的更多便利流程。
