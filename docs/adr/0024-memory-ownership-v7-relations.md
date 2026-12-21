# ADR-0024：记忆所有权 v7（称呼、别名与群内关系状态）

- 状态：Accepted
- 日期：2026-12-21
- 相关：[ADR-0023](0023-memory-ownership-v6-media-memory.md)、[ADR-0021](0021-memory-ownership-v5-core-rules.md)

## 背景

`addresses`（称呼）、`user_aliases`（用户给助手的别称）、`social`（群内关系状态）
仍以 `(group_id,user_id)` 复合主键区分；同群两个助手会共享或冲突这些关系配置。
它们属于助手与人的关系记忆/偏好，应按助手归属。

## 决策

1. 三张表增加 `assistant_id`，旧库启动时重建表（旧唯一/主键不含所有者）：
   - `addresses` PK → `(assistant_id, group_id, user_id)`；
   - `user_aliases` PK → `(assistant_id, group_id, user_id)`；
   - `social` PK → `(assistant_id, group_id, user_id)`；
   - 旧数据按当前 `ASSISTANT_ID` 回填，索引重建（`idx_addr_group`、`idx_ualias_group`）并新增 owner 索引。
2. 存储 API 都接受可选 `assistant_id`（默认当前助手）：
   - `store.address_store`: get/set/clear/list/stats（is_owner_uid / owner_uids 仍是身份判断）；
   - `store.user_alias_store`: get/set/clear/list/stats（matches_at 是纯规则）；
   - `store.relations`: get_social/save_social/social_stats。
3. feature、blocks、agent、工具调用签名不变，默认当前助手；同群不同助手的称呼、别称、
   熟悉度/互动次数互不影响。
4. 新增 `tests/selftest_memory_owner_relations.py`。

## 不包含

`members`（成员资料/名册缓存）、`lexicon`（群梗）、`name_stats`（称呼统计）仍未迁移；
`group_id` 列名仍未改为 scene_id；可见性标签未实现。
