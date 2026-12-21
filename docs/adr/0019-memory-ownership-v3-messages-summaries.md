# ADR-0019：记忆所有权 v3（对话消息与摘要归属助手）

- 状态：Accepted
- 日期：2026-12-21
- 相关：[ADR-0018](0018-memory-ownership-v2-group-log.md)、[ADR-0017](0017-memory-ownership-v1-facts.md)

## 背景

`facts/fact_links`、`group_log` 已归属助手；但用于当前对话窗口、摘要和关键词搜索的
`messages` 与 `summaries` 仍只有 group_id。B3 需要把“经历与对话记忆”也收敛到同一个
assistant_id 所有者。

## 决策

1. `messages`、`summaries` 增加 `assistant_id TEXT NOT NULL DEFAULT ''`。
   - 新库 schema 含列；旧库启动幂等 ALTER，空值回填当前 `config.ASSISTANT_ID`；
   - 索引 `idx_msg_owner(assistant_id, group_id, id)`、
     `idx_summary_owner(assistant_id, group_id, id)`；
   - messages FTS5 触发器只维护 rowid/content，不变。
2. `store.messages` API 接收可选 `assistant_id`（默认当前助手）：
   `add_message / recent_messages / messages_after / search_messages`（含 FTS 与 LIKE 回退）、
   `stats`（messages/facts/summaries 三个计数都按同一所有者）。
3. `store.memory` 的 `get_summary / set_summary` 按 assistant_id 过滤；摘要每群最多保留 3 条
   的清理也只针对同一所有者，不删别的助手摘要。
4. 上层调用（agent 的窗口/摘要、scene 回复历史、search_history 回退）无需改签名，
   默认读取当前助手；测试用显式 assistant_id 验证隔离。
5. 新增 `tests/selftest_memory_owner_messages.py`。

## 不包含

- 其余记忆表（messages/summaries 之外的 diaries、milestones、lessons、core_memory、
  members、lexicon、learned_rules、image_index 等）仍未迁移；
- `group_id` 列名未改名为 scene_id；未实现场景可见性标签、多助手产品语义；
- 未改动 FTS 索引的内容（仍为所有行），只在查询 join 时按 owner 过滤。
