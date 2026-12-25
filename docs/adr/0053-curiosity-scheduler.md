# ADR-0053：好奇队列受控探索调度

- 状态：Accepted
- 日期：2026-12-25
- 相关：ADR-0044（学习成长 v2）、ADR-0050（好奇队列）

## 背景

兴趣/好奇候选（kind=interest）此前只是列表，没有调度。需要在不执行外部动作、不
增加工具权限的前提下，给好奇队列一个低频、受控的“探索提示”。

## 决策

1. `learning_curiosity_runs` 记录 note_id、prompt、status、created；当前仅用于只读提示。
2. host 学习 tick 调 `maybe_curiosity`：
   - 全局默认 `LEARNING_CURIOSITY_INTERVAL_SEC=604800`（每周最多生成 1 条提示）；
   - 只从 kind=interest、status=candidate 且近 interval 内未被调度过的条目中选一个；
   - 用 `llm.chat_text` 生成 1–2 句内部“下次可以从哪里留意/可以向主人问什么/
     可以做的一个极小资料探索”的 prompt；失败时退化为纯模板提示，不阻塞调度；
   - 写入 `learning_curiosity_runs` 和 `learning_runs(trigger='curiosity_prompt')`；
   - **不调用任何工具、不访问网络、不执行任务、不改自我/规则、不对外发消息**。
3. 主人工具 `learning_curiosity_prompts` 查看最近提示；原 `learning_curiosities`
   仍只列 interest 候选。提示不会自动注入群聊或私聊上下文。
4. 调度受 `LEARNING_ENABLED` 与 learning 租约保护；每周一条不占用 dreaming 的
   每日模型调用上限算法（count_runs_since 只算 auto/manual）。

## 限制

- 只是“小探索提示”，不是实际研究/搜索/实践；后续若要自动研究需另行设计工具权限和预算。
- 选择兴趣条目是轮转/最近最少调度，不是重要性评分。
- 尚无主人对提示的“已做/不感兴趣”反馈状态机。
