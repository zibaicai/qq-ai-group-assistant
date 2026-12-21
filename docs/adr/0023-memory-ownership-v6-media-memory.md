# ADR-0023：记忆所有权 v6（图片索引与表情包发送记录）

- 状态：Accepted
- 日期：2026-12-21
- 相关：[ADR-0022](0022-self-reflection-growth-loop-v1.md)、[ADR-0020](0020-memory-ownership-v4-episodic.md)

## 背景

`image_index`、`sticker_sends` 仍只有 group_id。图片索引是助手看过的图片记忆元数据，
发送记录是其表达行为的冷却历史；它们也应按助手归属，否则同群多个助手会互相影响。

## 决策

1. 两张表增加 `assistant_id TEXT NOT NULL DEFAULT ''`，旧库启动幂等 ALTER + 空值回填；
   新建 owner 索引 `idx_img_owner(assistant_id, group_id, id)`、
   `idx_sticker_sends_owner(assistant_id, group_id, ts)`。
2. `store.image_index` 全部 API 接受可选 assistant_id：add/get/recent/set_caption/mark_viewed/
   recent_unique_for_user/cleanup_expired/cleanup_orphans/cleanup_orphans_all/evict_oldest/stats；
   孤儿清理同时匹配同一所有者的 group_log，不删其他助手图片。
3. `store.sticker_log` 的 record/last_any/count_since/keys_since/cleanup 均按所有者过滤，
   冷却/小时上限/去重记录互不影响。
4. feature 调用签名不变，默认当前助手。
5. 新增 `tests/selftest_memory_owner_media.py`。

## 不包含

`members / addresses / user_aliases / lexicon / name_stats / social` 等群资料/关系表仍未迁移；
`group_id` 列名仍未改为 scene_id；场景可见性标签未实现。
