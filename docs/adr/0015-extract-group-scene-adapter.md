# ADR-0015：QQ 群聊场景适配器抽离

- 状态：Accepted
- 日期：2026-12-21
- 相关：[ADR-0013](0013-extract-c2c-scene-adapter.md)、[ADR-0011](0011-scene-policy-v1.md)

## 背景

C2C 已抽为 `scene_c2c.py`，但 QQ 群聊的采集/触发/队列/回复仍在 main。至此
main 只应做入口组合：传输注册、健康循环、去重、按场景分流、启动/周期任务。

## 决策

1. 新增 `scene_group.py`，拥有群聊状态与流程：
   - pending / timers / locks / cooldown / alias_cooldown / state_guard；
   - 最近消息环形缓冲与主动发言排队（`_remember_recent`、`_maybe_proactive`、
     `_proactive_turn`）；
   - 文本 @ 兜底与 bot 身份 dict（`bot`）；
   - `handle_event(ev, raw_event)`：群日志、社交/别名/梗/称呼观察、触发/别称冷却、
     feature hooks、合并窗口；
   - `flush(group_id)`：调用 agent、feature 回复后处理、安全过滤、发送/重试、
     图片动作、历史与群日志写入、成功计数回调。
2. `main.py`：
   - 只保留 transport 解析、全局 message-id 去重、私聊/群聊分流、健康/启动/每日任务；
   - 保留 `_pending / _timers / _locks / _cooldown / _alias_cooldown / _flush / _BOT`
     兼容别名指向适配器同一对象；旧测试与调用不破；
   - `scene_group.configure(on_handled=...)` 注入 health 计数回调。
3. 顺带修正 `@昵称` 后接 thin space 时只匹配短模式而留下空白的旧问题（长模式优先）。
4. 行为不变：触发条件、合并、冷却、功能钩子、回复动作、主动发言均复用原逻辑。

## 不包含

- 群专用工具和核心块仍在 `tooling/tools` / `blocks.py`；
- 记忆表仍按 group_id 索引；
- `main` 里仍保留健康循环、每日衰减、告警等运维编排（它们是运行维护，不是群聊业务）。
