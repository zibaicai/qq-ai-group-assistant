# ADR-0050：学习维护、自动技能草稿与好奇队列

- 状态：Accepted
- 日期：2026-12-25
- 相关：ADR-0044（学习成长 v2）、ADR-0049（技能任务验证）

## 背景

v2 还缺近似去重、主题矛盾暂停、自动技能草稿、好奇队列与周摘要。要求是：不能静默丢弃
旧知识，不能用相似文本直接覆盖，也不能让好奇队列自动变成对外动作。

## 决策

1. **近似去重**：同来源场景内用规范化文本的 `SequenceMatcher`（默认阈值 0.78）找
   近似候选。dream 对近似文本新建 **candidate**，加 `learning_links`
   (`target=learning_notes, relation=duplicate_of`) 而不是自动合并或直接注入。
   主人用 `learning_merge_notes(source, into)` 合并：source 标 rejected，保留
   `merged_from` 审计链接，不改写目标文本。
2. **主题矛盾**：dream 的 JSON 可选 `contradicts`（已有笔记 id 数组），写入
   `learning_links(relation='contradicts')`；旧笔记若 active/trial，暂停为 dormant
   （30 天后按衰减退役）。主人用 `learning_resolve_conflict(keep, drop)` 决定：
   keep 设 active，drop 标 rejected；不删除。低置信/无证据关系不会自动生成。
3. **自动技能草稿**：host 学习 tick 的 `auto_draft_skills` 会给 trial/active 的
   procedure 笔记建立 `learning_skills` 草稿（status=draft，task_names=[]，步骤先取
   笔记文本）。草稿不可被 task_result 验证，直到主人 `learning_skill_prepare` 绑定
   预授权任务模板；不会自动获得工具权限或 validated。
4. **好奇队列**：kind=interest 的笔记即队列（`learning_curiosities` 只读工具）；
   只用于以后探索，不进入试用/注入，不自动触发对外动作；dream 仍可产生 interest
   candidate，但数量/频率沿用现有 dreaming 限制。
5. **周摘要**：`weekly_digest` 汇总近 7 天新笔记数、当前状态、反馈、技能状态；
   `learning_digest` 工具和 host 只读接口按需查看，不主动推送。
6. 未绑定的本地任务结果只记 `local_task_runs`；近似候选和矛盾笔记不会进入
   `recalled notes` 的 trial/active 注入集合。

## 限制

- 近似文本阈值为字符相似度，只用于提出 duplicate 候选；不替代语义合并审查。
- 矛盾检测依赖 dreaming 模型给出 `contradicts` 证据（需已有笔记 id），没有独立的
  语义 NLI；旧笔记暂停不等于删除，主人可恢复/裁决。
- 自动技能草稿尚无自动任务绑定、自动步骤总结；需要主人 `prepare`。
- 兴趣/好奇队列尚无独立研究任务/预算调度，仅作为候选清单。
- 学习检索已后续按 ADR-0051 并入 memory_activation 的统一召回块；memory 与 learning
  各自内部排序未合并成单一公式。
