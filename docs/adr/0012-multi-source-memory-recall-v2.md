# ADR-0012：多来源记忆召回 v2

- 状态：Accepted
- 日期：2026-12-21
- 相关：[ADR-0010](0010-cue-triggered-memory-activation-v1.md)、[ADR-0009](0009-cross-scene-group-history-recall.md)

## 背景

v1 自动回忆只把 `group_log` 原文注入；日记、里程碑、事实已经在库里（不少成为
静态块或需要工具调用），但线索出现时不会自动想起它们。只被摘要过、没有命中原话的
内容因此可能漏掉。

## 决策

1. 存储层增加多来源 scoped 检索：
   - `episodic.diaries_search_scoped`：按关键词/群/日期查日记；
   - `episodic.milestones_search_scoped`：按关键词/群/时间查里程碑；
   - `memory.facts_search_scoped`：只查当前有效事实；`user_id=0` 群级，
     `>0` 群级+该用户，`None` 全部；按关键词/群/时间过滤。
2. `memory_recall.search_knowledge` 把三者统一为带来源的 hit：
   `source`（diary/milestone/fact）、`id`、`group_id`、`when`、`text`；
   `render_memory_hits` 用【日记】【里程碑】【事实】并带日期与群号渲染。
   聊天原文仍走 `search_group_history`，可用 `chat_hits` 归一成同形 hit。
3. 线索激活对每个候选词同时查群聊原文和三类笔记：
   - 最多取 4 条，按“命中词长度 × 来源权重（群聊 1.0 / 日记 1.2 / 里程碑 1.3 /
     事实 1.15）+ 时间”排序；
   - 块标题改为 `【自动回忆·候选记忆】`，明确是候选而非确定结论；
   - 仍未引入向量/LLM 抽取；只读取当前有效事实。
4. **隐私边界**：
   - 群聊只查当前群；事实只含群级 + 当前提问者的专属事实；
   - 主人私聊可跨群查日记/里程碑/群级事实，但**自动召回不带其他成员的个人事实**；
   - 非主人私聊不激活；主人显式工具 `search_group_history` 仍只查群聊原文。
5. `recall_block` 增加 `user_id` 参数供 group 场景限定事实；`agent.build_messages`
   传入。未实现统一手动多来源工具、lessons 接入、图片记忆接入、存储主键迁移。

## 后果

- 有线索时，日记、里程碑、群事实、当前用户事实会与群聊原文一起参与候选排序，
  带出处进入 `recalled_history`；
- 潜在风险：摘要型记忆比原文更易过时/模糊，且来源权重是启发式；块仍明示候选与回查；
- 新增 `tests/selftest_multi_source_recall.py`；README 自检数变 34。
