# ADR-0051：学习笔记并入统一召回块

- 状态：Accepted
- 日期：2026-12-25
- 相关：ADR-0044（学习成长 v2）、ADR-0050（维护/好奇）

## 背景

v2 要求学习笔记并入现有记忆召回，而不是再占独立 slot；同时还要保持注入归因
（turn/injection）和字节/字符预算。此前 `learning_notes` 在 slots 中单独占 order 33，
`memory_activation.recall_block` 只处理“上次/记得”类线索，两个块各自注入。

## 决策

1. `features/learning` 注册 `feature_api` provider `learning_recall`；
   `memory_activation.recall_block` 在每次有文本时调用该 provider，将返回块并入
   `recalled_history` 注入内容，不再把 `learning_notes` 注册为独立 slot。
2. provider 用同一个 `TurnContext` 字段（group/user/text/now/scene_type/session/turn_id/
   injection_id）调用学习召回；有/没有回忆线索都会尝试学习召回，学习块不需要
   “上次/记得”等词才出现。`allow_memory=False`（例如非主人 C2C）仍可仅返回学习块，
   不扩大既有记忆来源的可见性。
3. 如果既有 memory_activation 有候选，返回文本为 memory 块 + 学习块，统一进入现有
   `recalled_history` slot 的预算；没有 memory 命中时只返回学习块。排序仍是两个
   来源各自内部的既有相关性排序（未引入第三方向量/新评分器），注入记录照旧写
   `learning_injections` pending，发送成功后确认曝光。
4. `learning_block.render_block` 保留为可单独测试的渲染函数/provider 实现入口，
   但不再是 slots 注册块；`selftest_slots` 移除 learning_notes 独立块断言。

## 后果 / 限制

- 学习召回与既有自动回忆共享同一个注入槽位、预算与记录链路，减少重复提示；
- 不是把 memory 与 learning 的排序分数合并成一个统一公式；若未来需要统一排名，
  应在不改可见性/归因前提下另立决策；
- 不引入向向量、第三套数据库或外部依赖；
- 旧构建中独立 learning_notes 插槽不再出现，调用方如需独立渲染可继续使用
  `learning_block.render_block`。
