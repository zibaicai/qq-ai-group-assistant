# QQ 官方 C2C 场景适配器

> 已实施：ADR-0013。私聊流程从 main 抽到 `scene_c2c.py`。

## 模块职责

`scene_c2c.py` 负责：

- `allowed(ev, uid)`：C2C 开关、已映射主人、`C2C_ALLOW_FROM` 白名单；
- `is_owner(ev, uid)`：已映射主人或 `C2C_OWNER_FROM`；
- `handle_event(ev)`：准入 → 记录 owner → 3 秒合并窗口 → `flush`；
- `flush(gid)`：私聊锁、批次合并、`agent.run_agent(is_private=True, is_owner=...)`、
  安全过滤、写私聊历史、发送与一次重试；
- 自己的 pending / timers / locks；
- 成功发送后调用 `configure(on_handled=...)` 注入的回调（main 用于 health 计数）。

`main.py` 只做事件去重和 `if ev.is_private: _handle_private_event(ev)` 分流。
保留同名兼容别名指向适配器对象，旧测试和调用继续可用。

## 为什么不是 ScenePolicy 本身

`scenes.py` 是声明式策略（工具范围/记忆范围/上下文开关）；`scene_c2c.py` 是实际处理
C2C 事件的适配器。两者一个管“策略长什么样”，一个管“事件怎么处理”，不混在一起。

## 尚未做

- QQ 群聊入口仍混在 main；
- group 专用工具/块还没迁入 scene 模块；
- 记忆表长期所有权仍以 group_id 索引。
