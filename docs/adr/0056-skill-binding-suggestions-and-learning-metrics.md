# ADR-0056：技能任务绑定建议与学习指标/长期回归

- 状态：Accepted
- 日期：2026-12-25
- 相关：ADR-0048（任务模板）、ADR-0049（技能验证）、ADR-0052（草稿提炼）

## 决策

1. **只建议不授权**：`learning_skills` 增加 `suggested_tasks`、`suggestion_reason`、
   `suggested_at`。自动/主人触发的 `suggest_task_bindings` 只能从
   `local_task_catalog` provider 返回的已启用模板名中选最多 3 个建议；提示词
   catalog 有可选 `description`（只读摘要，不泄露 argv/cwd/环境）。未知任务名被过滤；
   只写建议字段，绝不修改 `task_names`、`status`、task 模板或执行任务。
2. `learning_skill_suggest(note_id)` 主人工具强制重算；`learning_skills` 显示建议；
   仍需主人 `learning_skill_prepare` 明确绑定才进入验证。自动调用默认 24h 最多
   `LEARNING_SKILL_SUGGEST_MAX_PER_DAY=4` 次，只针对 extracted_ok 的 draft。
3. **周摘要指标**：`weekly_digest` 在原有新建/状态/反馈/技能之外增加 7 天
   `injections_7d` 状态、trial state、skill_runs outcome、conflict_reviews relation、
   curiosity_prompts_7d、skills_refined_7d、task_suggestions_7d。主人工具
   `learning_digest` 与 `GET /host/v1/learning/digest` 同步返回；仍不主动推送。
4. **长期回归**：新增 `tests/selftest_learning_longterm.py`，独立测试 assistant_id，
   验证无曝光 trial 15 天延长/31 天关闭、active 45 天休眠/120 天退役、连续两次任务
   失败技能退役；不依赖真实时间等待。
5. 所有新增 LLM 调用走现有 `llm.chat_text` 预算与 `learning_runs` 审计；无新增工具
   权限、外部动作或本体执行。

## 限制

- 建议只是 LLM 对模板描述的猜测，不保证合适，也不构成授权；
- 指标是当周计数，不是长期留存/因果效果实验；长期回归是时间旅行测试，不等同线上观察。
