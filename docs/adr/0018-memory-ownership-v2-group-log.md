# ADR-0018：记忆所有权 v2（群聊日志归属助手）

- 状态：Accepted
- 日期：2026-12-21
- 相关：[ADR-0017](0017-memory-ownership-v1-facts.md)、[ADR-0009](0009-cross-scene-group-history-recall.md)

## 背景

事实层已归属助手；群聊原文 `group_log` 仍只有 group_id。跨群检索、自动回忆、
owner 私聊跨场景读都依赖它；若它仍以群为唯一归属，B3 只完成了一半的读取语义。

## 决策

1. `group_log` 增加 `assistant_id TEXT NOT NULL DEFAULT ''`：
   - 新库 schema 含列；旧库启动幂等 ALTER，空值回填 `config.ASSISTANT_ID`；
   - 建索引 `idx_glog_owner(assistant_id, group_id, created)`；
   - FTS5 触发器保持只索引 content/rowid 不变。
2. `store.group_log` API 全部按 assistant_id 过滤/写入（默认当前助手）：
   `add / day_messages / groups_on_date / cleanup / cleanup_all / search /
   search_scoped / stats`；group_id 仍作为场景过滤保留。
3. 上层 `memory_recall.search_group_history`、`memory_recall.search_knowledge`、
   `memory_activation`、`search_history` 等无需改调用签名，自动只读当前助手。
   多助手可显式传 assistant_id（如群历史清理/迁移）。
4. 新增 `tests/selftest_memory_owner_log.py`：检索/跨群搜索/按日/统计/清理隔离、
   迁移列与默认写入。

## 后果

- 同一群中不同 assistant_id 的群聊日志互不可见，清理只清指定所有者的旧行；
- 云端当前 `group_log` 预迁移回填当前 ASSISTANT_ID；
- 仍待迁移：messages、diaries、milestones、lessons、core_memory、summaries、members、
  lexicon、learned_rules、image_index 等；`group_id` 列名尚未重命名为 scene_id。
