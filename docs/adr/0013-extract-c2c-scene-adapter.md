# ADR-0013：QQ 官方 C2C 场景适配器抽离

- 状态：Accepted
- 日期：2026-12-21
- 相关：[ADR-0005](0005-private-chat-c2c.md)、[ADR-0006](0006-assistant-capability-scene-boundary.md)、[ADR-0011](0011-scene-policy-v1.md)

## 背景

ScenePolicy 把消费侧场景差异集中了，但 C2C 私聊的准入、排队、回复、发送重试等
仍全部写在 `main.py`。这些是场景适配，不是通用编排，应当离开入口。

## 决策

1. 新增 `scene_c2c.py` 场景适配器，拥有：
   - 私聊访问策略 `allowed` / 主人判断 `is_owner`；
   - 私聊事件处理 `handle_event` 与聚合后的 `flush`；
   - 私聊独立的 pending / timers / locks / state_guard；
   - 私聊回复的安全过滤、历史写入、发送与失败重试；
   - 成功发送后的 health 计数通过 `configure(on_handled=...)` 注入回调，
     适配器不直接依赖 main。
2. `main.py`：
   - `on_event` 对 `ev.is_private` 只做去重后委派给适配器；
   - 保留 `_private_allowed / _private_owner / _private_pending / _private_timers /
     _handle_private_event / _flush_private` 作为兼容别名（指向适配器同一对象），
     旧测试/调用不破；
   - `_inc_handled` 回调仍更新全局 health；
   - 删除 main 中的私聊实现和状态。
3. 行为不变：白名单/owner 判断、直接触发、独立队列、不写群日志、不触发群 hook、
   私聊回复路径均保持。现有 `tests/selftest_private_chat.py` 回归并新增“main 别名
   指向 adapter”的断言。

## 不包含

- QQ 群聊主流程仍在 main；下一步可抽 `scene_group.py`；
- group 专用工具/块仍在 core；记忆表所有权迁移仍未做；
- ScenePolicy 仍是消费侧策略，不是完整依赖注入容器。
