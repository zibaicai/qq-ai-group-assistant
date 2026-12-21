# QQ 群聊场景适配器

> 已实施：ADR-0015。C2C 之后，群聊事件流程也从 main 抽到 `scene_group.py`。

## 职责

- `handle_event(ev, raw_event)`：写群日志、社交触达、最近缓冲、成员/别名采集、
  梗采集、称呼统计、触发与别称冷却、feature `on_message`/`on_trigger` 事件、
  合并窗口入队；
- `flush(group_id)`：agent 调用、feature 回复处理、安全过滤、发送/重试、图片动作、
  历史/群日志写入、health 回调；
- 主动发言：最近消息环形缓冲、`_maybe_proactive`、`_proactive_turn`；
- 群聊状态：pending/timers/locks/cooldown/alias_cooldown/state_guard；
- `bot` 身份 dict 及文本 `@` 兜底（长模式优先，避免 thin space 残留）。

## main 还剩什么

transport 解析、全局 message-id 去重、私聊/群聊分流、传输注册、健康循环、
每日衰减、告警、启动与关闭。群聊/私聊实现均不再写在 main。

main 保留兼容别名：`_pending/_timers/_locks/_cooldown/_alias_cooldown/_flush/_BOT`
均指向 `scene_group` 同一对象；`_BOT` 别名让健康循环/启动阶段的 bot 身份更新继续生效。

## 后续

群专用工具与核心块仍待迁到场景模块；记忆表所有权仍以 group_id 索引。
