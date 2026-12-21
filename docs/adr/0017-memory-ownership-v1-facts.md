# ADR-0017：记忆所有权 v1（事实与事实关联归属助手）

- 状态：Accepted
- 日期：2026-12-21
- 相关：[ADR-0006](0006-assistant-capability-scene-boundary.md)、[ADR-0009](0009-cross-scene-group-history-recall.md)

## 背景

读层已经能以助手为主体跨场景回忆，但 `facts` / `fact_links` 的存储行仍只按
`group_id` 归属，没有记忆所有者字段；`group_id` 同时承担“场景”和“所有者”两种含义。
B3 的下一步是把所有权落到存储层，而不是仅在读取时包装。

## 决策（第一刀：语义事实）

1. `facts` 与 `fact_links` 增加 `assistant_id TEXT NOT NULL DEFAULT ''`：
   - 新库 schema 直接含列；旧库在 `store/db.py` 幂等 `ALTER TABLE`；
   - 启动迁移把空值回填为当前 `config.ASSISTANT_ID`（不丢旧事实/关联）；
   - 建 owner 索引 `(assistant_id, group_id, user_id, valid_to)` 与
     `(assistant_id, group_id)`。
2. `store.memory` 的事实 API 全部按 `assistant_id` 过滤/写入（默认取 `config.ASSISTANT_ID`，
   支持显式传参用于隔离测试）：
   - `add_fact` 的去重、topic 取代、邻居链接、`_link`；
   - `facts_for / list_facts / facts_search_scoped / facts_as_of / fact_timeline`；
   - `facts_related / fact_links_of / link_stats / forget / fact_stats`。
3. **语义**：`assistant_id` 是记忆所有者；`group_id` 以后只是来源场景键。
   同一群同一用户的 A/B 两个助手不会互相读取/取代/统计事实；删除/失效只作用于同一所有者。
4. 新增 `tests/selftest_memory_owner.py` 验证迁移列、隔离、topic 取代、时间线、关联、
   forget、统计。

## 不包含（仍是迁移债务）

- 其余记忆表（messages、group_log、diaries、milestones、lessons、core_memory、summaries、
  members、lexicon、rules、image_index 等）仍按 group_id 索引，没有 assistant_id；
- 没有实现多助手完整产品语义、场景可见性/隐私标签、跨助手共享；
- 没有把 `group_id` 列重命名为 scene_id；`group_id` 仍是该场景的数值 id；
- 没有新增 facts 迁移以外的数据迁移或 UI。

## 后果

- 语义事实率先成为“助手拥有、场景只是来源维度”的存储资产，为后续迁移其他表提供
  形式（assistant_id + 场景标签）和测试样式；
- 旧数据通过默认 ASSISTANT_ID 回填，保持现有数据可读；多个助手测试可见隔离。
