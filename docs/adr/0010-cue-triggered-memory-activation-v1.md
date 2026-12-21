# ADR-0010：线索触发的群聊记忆激活 v1

- 状态：Accepted
- 日期：2026-12-21
- 相关：[ADR-0009](0009-cross-scene-group-history-recall.md)、[ADR-0006](0006-assistant-capability-scene-boundary.md)

## 背景

ADR-0009 让主人能手动跨群查历史，但普通群聊里模型仍不会自动想起“上次/之前/那天”
说过的相关事情。之前的记忆理念是“线索 → 联想 → 回查原文”，本 ADR 落地最小规则版，
先不引入向量/LLM 抽取，也不把所有历史常驻上下文。

## 决策

1. **只在有回忆线索时激活**：当前消息命中 `上次/之前/以前/那次/当初…`、
   `记得/说过/聊过/提过`、日期线索等词才检索；没有线索不注入任何东西。
2. **纯规则提词**：`memory_activation.extract_terms` 去掉线索词和常见停用词，
   从中文片段生成 2–4 字候选词（没有分词/模型调用）；每个候选词用
   `memory_recall.search_group_history` 查保留中的 `group_log`。
3. **来源与权限边界**：
   - 群聊只检索当前 `group_id` 的群聊历史，不跨群；
   - 只有主人私聊（`is_private=True, is_owner=True`）可跨群检索；
   - 非主人私聊不激活；
   - 结果只来自 `group_log`（最新 1000 条 ∪ 7 天），不查日记/里程碑/事实/私聊全文；
   - main 会把当前消息先写进 group_log；激活层排除与当前文本相同且 60 秒内写入的行。
4. **注入为候选证据**：按命中词长度和新鲜度取最多 4 条，放进 order=32 的
   `recalled_history` 块，带时间/群号/说话人；块首尾明确说“候选原文、可能只部分相关、
   不要编造”，可用 `search_history`（群聊）或 `search_group_history`（主人私聊）回查。
   `recalled_history` 块两种场景都可渲染，但内容只在上面允许的调用路径非空。
5. **不做**：LLM 线索提取、语义向量召回、自动写入/改写记忆、跨来源融合排序、
   主动追问；这些留到后续。

## 后果

- 群聊出现“上次说的…”时，prompt 多出最多 4 条原文候选，可能提升上下文连续性，
  也可能带入弱相关片段；候选性质由块文本约束；
- 主人私聊中可自动想起跨群的相关原文；非主人仍只能聊私聊上下文，不能看群历史；
- 新增 `tests/selftest_memory_activation.py` 覆盖触发、跨群边界、当前消息排除、
  group/private prompt 注入；`selftest_slots` 期望块顺序加入 `recalled_history`。
- 记忆存储主键迁移、正式场景适配器抽离仍是后续事项。
