# ADR-0021：记忆所有权 v5（核心记忆与已批准规则）

- 状态：Accepted
- 日期：2026-12-21
- 相关：[ADR-0020](0020-memory-ownership-v4-episodic.md)、[ADR-0014](0014-rule-learning-v1.md)

## 背景

`core_memory`（常驻核心记忆）和 `learned_rules`（主人批准的规则）仍是 group_id 索引，
没有 assistant_id。它们的行为和知识都属于助手，不应只按群归属。

## 决策

1. `core_memory`、`learned_rules` 增加 `assistant_id` 字段：
   - 新库 schema 含列；旧库启动时幂等 ALTER，空值回填当前 `config.ASSISTANT_ID`；
   - 新建 owner 索引 `idx_core_owner(assistant_id, group_id, id)`、
     `idx_learned_rules_owner(assistant_id, group_id, status, scope, user_id)`。
2. `store.memory` 的核心记忆 API 全部接受可选 `assistant_id`：
   `core_add / core_list / core_remove / core_stats`；
   `core_add` 的查重、8 条上限、删除旧项都只在同一所有者内生效。
3. `store.rules` 的所有读取/写入/状态变更函数接受可选 `assistant_id`：
   `add_rule / get / find_duplicate / count_today / set_status / list_rules /
   approved_for_context`；rule_id 查询要匹配 owner，同号规则不会跨助手批准或撤销。
4. `features/rule_learning.py` 和记忆工具调用不改变签名，默认只读写当前助手自己的规则、
   核心记忆；同群不同助手的每日提案额度、规则上下文互相隔离。
5. 新增 `tests/selftest_memory_owner_core_rules.py`。

## 不包含

其余 group-indexed 表（members、lexicon、image_index、addresses、sticker_sends、
search_cache/metrics 等）尚未迁移；group_id 列名尚未改为 scene_id；可见性标签未实现。
