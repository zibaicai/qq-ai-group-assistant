# ADR-0005：QQ 官方 C2C 私聊场景

- 状态：Accepted
- 日期：2026-12-21
- 相关规则：[ARCHITECTURE.md A15](../../ARCHITECTURE.md)
- 设计：[docs/design/私聊-C2C-设计.md](../design/私聊-C2C-设计.md)

## 背景

云端 QQ 官方通道已经能收到 `C2C_MESSAGE_CREATE`，也能通过
`/v2/users/{openid}/messages` 发私聊，但业务层把它当普通群消息：
`at_me` 只对 `GROUP_AT_MESSAGE_CREATE` 为真，`main` 的触发条件只认
`at_me or prefixed`，私聊消息没有 `@`/前缀，最终只写记录后被 `return`，不会调用
agent。结果是“私聊消息被吞”。

社区适配器（NoneBot adapter-qq、AstrBot、nanobot、Hermes）都把 C2C 当作直接消息：
`to_me=True` / `MessageType.FRIEND_MESSAGE`、独立的 `user_openid` 作者字段、
独立的 `friend`/`c2c` 会话与场景、独立发送 API，并在入口做 DM 访问策略与去重。

## 决策

1. `Event` 增加 `chat_type`（`group` | `c2c`）和 `is_private` 属性；QQ 官方解析
   `C2C_MESSAGE_CREATE` 时：
   - `chat_type="c2c"`、`at_me=True`（私聊天然直达）；
   - `external_id` 使用 `author.user_openid`，不再混用群聊的 `member_openid`；
   - `group_key` 仍是 `c2c:<user_openid>` 的独立会话键，`group_id` 是内部合成桶。
2. 入口去重：按平台、场景、message id（`reply_to` 或 `raw.message_id`）在
   `main` 保留 300 秒/2048 条的已处理集合，重复事件直接忽略。
3. 私聊访问策略（默认拒绝未映射用户）：
   - `C2C_ENABLED=0` 关闭全部私聊；
   - 已映射到主人 QQ 的内部 uid（`is_owner_uid`）自动允许；
   - 其他用户必须在 `C2C_ALLOW_FROM`（user_openid 列表）中；
   - 未授权/关闭时只发送“私聊暂未开放。”，不调用 agent、不写历史。
4. 私聊是独立场景：在 `main` 中走单独的待处理队列/合并窗口/发送路径，
   **不经过**群聊的 `after_parse`、`on_message`、`on_trigger`、群 feature 回复处理、
   主动发言和冷却逻辑。私聊消息不写 `group_log`，因此不进入群日记、群里程碑、
   图片索引、表情包等群级功能。
5. 私聊上下文只保留：规则/人格/称呼安全规则、用户级事实、私聊 messages 历史；
   群背景、群事实、群关系、群成员卡、群梗、群情和所有 feature 注入块跳过。
   `TurnContext.is_private=True`；`build_messages` 显式按场景取数据。
6. 工具：`agent` 在私聊向注册表请求 `("private",)` scope（群聊为 `("group",)`）；
   `group_info/member_info/set_address/set_bot_alias` 与功能工具
   `sticker_admin/view_image/record_correction` 声明为 group-only。
   `remember` 在私聊只允许 user scope；`recall_memory` 在私聊只查当前用户。
7. 第一版只支持 QQ 官方 C2C；OneBot 的私聊事件仍未启用。房间/频道私信不在范围。

## 后果

- 主人通过白名单 user_openid 可以私聊云端助手；其他用户默认拒绝。
- 私聊不会污染群聊日志、关系、里程碑、日记或图片/表情功能，也不会获得群级上下文。
- 群级功能/记忆不自动跨到私聊；未来如果要做“主人跨场景记忆”，需要单独决策并
  更新本 ADR/设计文档。
- `feature_api` 对私聊跳过所有 feature 注入块和回复后处理；如未来某功能要支持私聊，
  需要显式设计并更新 A15/测试，而不是默认共享。
- 新增 C2C 入口测试、上下文隔离测试与工具 scope 测试，见
  `tests/selftest_private_chat.py`。
