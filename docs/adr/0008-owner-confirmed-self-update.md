# ADR-0008：主人确认的自我更新入口与 owner 上下文

- 状态：Accepted
- 日期：2026-12-21
- 相关：[ADR-0006](0006-assistant-capability-scene-boundary.md)、[ADR-0007](0007-self-core-v1.md)

## 背景

ADR-0007 落了自己核心，但没有写入口。B4 要求核心自我慢变、只由有感反思或主人确认修改；
同时现有工具上下文只有 `is_admin`，没有“当前用户是否主人”的统一声明，私聊白名单
`C2C_ALLOW_FROM` 也不等于主人。若不补这一层，自我只能由代码直接写 DB。

## 决策

1. **ToolContext 增加 `is_owner: bool`**。这是工具运行时权限标志，不改变 `scope` 的
   场景语义（群/私聊）。`agent.run_agent(..., is_owner=None)` 默认用
   `store.address_store.is_owner_uid(user_id)` 判断；调用方可显式传入。
2. **私聊主人识别**：
   - `config.C2C_OWNER_FROM` 新增，独立于 `C2C_ALLOW_FROM`（后者只表示“允许私聊”）；
   - `main._private_owner(ev, uid)` = 已映射的主人 uid **或** C2C `user_openid` 在
     `C2C_OWNER_FROM` 中；
   - 私聊待处理批次额外保存 owner 标志，`_flush_private` 传给 `agent.run_agent`。
     群聊路径仍由 agent 默认用 `is_owner_uid` 判断。
3. **新增核心工具 `update_self`**（`tooling/tools/self_memory.py`）：
   - 参数 `field`（六个自我字段之一）+ `value`（完整新内容，≤2000 字）；
   - 运行时检查 `ctx.is_owner`，非主人返回“这件事只有主人能决定。”；非法字段/写失败拒绝；
   - 写入复用 `self_profile.save_value`；只改自我档案，不碰群记忆/配置/工具权限；
   - 描述明确要求模型只在主人明确要求时调用，群聊起哄/别人要求/一次情绪不得自动改。
   - 该工具是跨场景能力，不 import 场景模块，符合 B1；它只做主人确认后的显式写入，
     不是自主反思系统。
4. **本决策不包含**：自动反思触发、多人共同编辑/审批队列、版本历史 UI、回滚；
   未来若加，另写 ADR。

## 后果

- 本地/云端需要在 `.env` 配置 `C2C_OWNER_FROM`（填主人的 C2C user_openid）后，
  主人在私聊里让助手修改自我才生效；未配置时私聊仅 `C2C_ALLOW_FROM` 允许的用户
  可以聊天但不能写自我，符合“允许私聊 ≠ 主人”。
- 主人在群里若被 `is_owner_uid` 识别，也可以用同一工具。
- 测试覆盖：非主人拒绝、主人允许、非法字段拒绝；私聊 owner 标志经 `_flush_private`
  传到 `run_agent`。
- 仍保留 ADR-0007 的记忆/场景迁移债务；这不是 B3 的实现。
