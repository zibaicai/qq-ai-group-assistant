# ADR-0026：记忆召回 v3（教训/图片、相对时间与统一手动检索）

- 状态：Accepted
- 日期：2026-12-21
- 相关：[ADR-0012](0012-multi-source-memory-recall-v2.md)、[ADR-0010](0010-cue-triggered-memory-activation-v1.md)

## 背景

召回 v2 覆盖群聊原文、日记、里程碑、事实。仍缺：教训（lessons）、图片描述（caption），
以及自然语言中的相对日期（“昨天”“上周五”“最近3天”）不会转换为检索范围。
主人手动检索只有群聊原文工具，没有统一多来源入口。

## 决策

1. 存储层增加 scoped 查询：
   - `store.episodic.lessons_search_scoped(keyword, group_id?, start?, end?, limit?)`
   - `store.image_index.search_captions_scoped(keyword, group_id?, start?, end?, limit?)`
   均按当前 assistant_id 过滤。
2. `memory_recall.search_knowledge` 增加来源 `lesson`、`image`；`render_memory_hits`
   增加“教训/图片记忆”标签。自动回忆的权重增加 lesson=1.25、image=1.05，块文案
   更新为“群聊原文、日记、里程碑、事实、教训和图片描述”。
3. 新增 `memory_recall.relative_range_from_text`：识别上周X、上周、本周/这周、
   前天/昨天/今天、单独的周X/星期X、最近 N 天（中文数字）、M月D日；
   返回 `[start,end)` 本地时间戳。单独“今天”不作为回忆触发词，避免日常句误触发；
   “上周五/昨天/周X/最近N天”等可触发。
   `memory_activation.recall_block` 在检测到相对日期时用该范围限制群聊和知识检索；
   没有关键词但有日期范围时，用空关键词+日期范围浏览该时间段的候选。
4. 新增统一手动检索：`memory_recall.search_memories(...)` + 主人私聊工具
   `search_memories`（scope=private、is_owner 检查）；返回群聊原文/日记/里程碑/事实/
   教训/图片描述，带来源/时间/群号，按时间倒序；至少给关键词/日期/最近天数/群号之一。
   现有 `search_group_history` 保留为只查原文的工具。
5. 新增 `tests/selftest_memory_recall_v3.py`。

## 未包含

- 没有向量/embedding 语义召回；
- 自动回忆暂不含私聊消息（messages 表中的私聊原文）和用户图片本身（仅 caption）；
- 相对日期只识别常见中文表达，不做周/月复杂推理；
- 手动 `search_memories` 的跨来源事实权限仍仅群级事实（user_id=0），不含其他成员个人事实。
