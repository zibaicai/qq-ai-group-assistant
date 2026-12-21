# ADR-0020：记忆所有权 v4（情景记忆归属助手）

- 状态：Accepted
- 日期：2026-12-21
- 相关：[ADR-0018](0018-memory-ownership-v2-group-log.md)、[ADR-0019](0019-memory-ownership-v3-messages-summaries.md)

## 背景

事实、群聊日志、对话消息与摘要已归属助手；情景记忆（日记、里程碑、纠错、教训）
仍只按 group_id。并且 `diaries` 的 `UNIQUE(group_id,date)`、`milestones` 的
`UNIQUE(group_id,kind)` 会阻止同群不同助手拥有各自的当日日记/同类里程碑。

## 决策

1. 四张表加 `assistant_id`，默认当前 `config.ASSISTANT_ID`：
   - `diaries`、`milestones` 的旧唯一约束需改为包含 assistant_id，旧库启动时用
     “建新表→按原 id 复制→删旧表→重命名→重建索引” 的方式迁移；
     `UNIQUE(assistant_id, group_id, date)` / `UNIQUE(assistant_id, group_id, kind)`；
   - `corrections`、`lessons` 无此唯一约束，用幂等 `ALTER TABLE` 补列并回填；
   - owner 索引：`idx_diaries_owner`、`idx_milestones_owner`、`idx_corrections_owner`、
     `idx_lessons_owner`；保留原有 group 索引。
2. `store.episodic` 所有读写函数接受可选 `assistant_id`（默认当前助手）并过滤/写入：
   - 日记： `diary_get/put/recent_diaries/diary_search/diaries_search_scoped/diary_stats`
   - 里程碑： `milestone_exists/add/recent_milestones/milestones_search_scoped/core_milestone`
   - 纠错/教训： `correction_add/get/decide/pending_corrections/corrections_on`、
     `lesson_add/pinned_lessons/recent_lessons/lesson_search/lesson_pin/lesson_remove/episodic_stats`
   - 纠错批准后自动生成的教训也写回同一 assistant_id，pin 数量限制按助手隔离。
3. feature 的 episodic 模块、`memory_recall` 和自动回忆的调用签名不变，默认只读当前
   助手自己的情景记忆。
4. 新增 `tests/selftest_memory_owner_episodic.py` 覆盖：同群同日/同类允许各助手分别
   拥有、旧唯一约束已重建、日记/里程碑/纠错/教训/统计隔离、pin/remove 隔离。

## 后果与未完成

- 旧库的日记/里程碑数据保留原 id 与内容，回填当前 ASSISTANT_ID；迁移前已备份。
- 仍待迁移：`core_memory`、`members`、`lexicon`、`learned_rules`、`image_index`、
  `sticker_sends`、`addresses` 等。`group_id` 列名尚未改名为 scene_id，场景可见性标签未做。
