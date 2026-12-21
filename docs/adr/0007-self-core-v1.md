# ADR-0007：助手自我核心 v1 与 scene 声明

- 状态：Accepted
- 日期：2026-12-21
- 相关：[ADR-0006](0006-assistant-capability-scene-boundary.md)；ARCHITECTURE.md B1–B4

## 背景

ADR-0006 给了主体边界的长期方向，但代码里还没有任何属于“她”、独立于群的东西；
同时 `feature_api` 用 `is_private` 一刀切隐藏所有功能块，块本身不声明自己适合哪些场景。
这是先从“自我”和“场景声明”两个低风险点落地第一步。

## 决策

1. **助手自我表 `assistant_self`**（store/db.py）：
   - 主键 `(assistant_id, key)`，字段 `value`、`updated`；
   - 默认 `ASSISTANT_ID=xiaolanyu`；不隶属于 group_id / 私聊；
   - 六个可演化字段：`name / origin / self_narrative / values / boundaries / goals`；
   - 默认内容是起点，不是不可变的角色卡；DB 中有行时覆盖默认值，空字符串表示有意留空。
2. **自我服务 `self_profile.py`**：提供 `load / render_block / save_value`；只允许上述六个键；
   v1 暂不暴露给模型工具或普通用户；等反思/主人确认流程设计后再开放写入口。
3. **每个场景都注入同一份 `self` 块**：加入核心 slots（order=7，required），
   放在 `canon` 之后；`agent.build_messages` 通过 `self_profile.render_block()` 装载。
   这是走向“她的自我不随场景改变”的第一个实际数据点。
4. **scene 由 block 声明，不再由 feature_api 根据 `is_private` 硬切**：
   - `slots.TurnContext.scene`（`group` / `c2c`；`is_private` 为兼容属性）；
   - `slots.Block.scenes`（默认两者都适用）；
   - `render_system` 只渲染当前 scene 适用的块；
   - `feature_api.register_block(..., scenes=...)` 透传；所有现有 feature 块显式声明 `scenes=("group",)`；
   - 核心块中 `group_profile / core / group_meta / owner / group_facts / member_card / lexicon / social` 声明 `group`；`rules / canon / self / user_facts / address_rules / style` 两种场景都保留。
5. **仍然保留的迁移债务（不在本 ADR 解决）**：
   - `group_id` 仍主导 messages / group_log / facts / memos / core_memory / diaries / milestones 等；
   - C2C 仍用合成 group_id；`agent.build_messages(..., is_private=...)` 仍为私聊读取做了场景分支；
   - 群专用工具仍在 `tooling/tools`；`feature_api` / main 仍按场景分派事件；
   - 下一步才做“记忆所有者从 group_id 迁向助手/会话”和场景适配器抽离。

## 后果

- 每个 prompt 多了约一百多字的【自我档案】块；修改需注意 token 预算（当前固定 required）。
- 自我测试（`tests/selftest_self_profile.py`）保证自我独立于 group_id、群/私聊同源、可持久化覆盖。
- `selftest_slots` 的默认块顺序加入 `self`，并测试 scene 元数据在私聊过滤群级块。
- 通过 `save_value` 写入的自我数据存在本地/云端 DB；后续备份（data 目录）会包含它。
- 尚未实现：自我反思/主人审批入口、跨场景记忆检索、按场景可见性的统一记忆库。
