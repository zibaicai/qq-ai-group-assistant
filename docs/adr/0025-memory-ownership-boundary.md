# ADR-0025：记忆所有权边界（助手记忆与场景共享/运维数据）

- 状态：Accepted
- 日期：2026-12-21
- 相关：[ADR-0006](0006-assistant-capability-scene-boundary.md)、[ADR-0024](0024-memory-ownership-v7-relations.md)

## 背景

事实、群聊日志、消息/摘要、情景记忆、核心记忆/规则、媒体索引、称呼/别名/关系状态
已带 assistant_id。仍有一批表按 group_id 索引。继续一律加 assistant_id 并非正确目标：
名册和群梗是场景共享知识；搜索缓存、审计与指标不是记忆。需要明确划分并结束这项迁移。

## 决策

1. **助手所有（已迁移）**：`assistant_self*`、`self_reflections`、`facts`/`fact_links`、
   `group_log`、`messages`/`summaries`、`diaries`/`milestones`/`corrections`/`lessons`、
   `core_memory`、`learned_rules`、`image_index`、`sticker_sends`、`addresses`、
   `user_aliases`、`social`。
2. **场景级共享上下文（保留 group_id，不归某一助手）**：
   - `members`：群成员/群名片/在群状态缓存，是群这一场景的事实，服务该群的任何助手
     可共享同一名册；
   - `name_stats`：群内称呼词频统计；
   - `lexicon`：群内梗/黑话，是群文化资产；
   - `identities`、`claim_codes`：平台身份映射与认领，不是记忆。
   它们仍通过 scene policy 和当前群上下文访问；同一助手跨群仍由助手自我的记忆统一。
3. **运维/缓存（group_id 可保留或为全局）**：`search_cache`、`search_log`、`proactive_log`、
   `files`（生成文件/配额索引）、`metrics` 等；不属于自我/记忆，不纳入所有权迁移。
4. `group_id` 列名保留为历史场景键；不在本轮做全局改名。未来如需多助手共享/隔离
   场景数据，由场景层策略决定，而不是把名册写进每个助手。

## 后果

- “助手价值记忆（事实/经历/关系/规则）归属于助手，场景只是访问维度；场景专属世界知识
  共享于场景”的 B3 目标形式化完成。
- 不再对 members/lexicon/name_stats 做 assistant_id 迁移；测试/文档以此边界为准。
- 场景可见性/隐私标签、多助手真实产品化仍是后续事项。
