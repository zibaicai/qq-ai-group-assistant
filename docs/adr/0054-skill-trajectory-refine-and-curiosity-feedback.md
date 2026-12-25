# ADR-0054：技能成功轨迹再提炼与好奇提示反馈

- 状态：Accepted
- 日期：2026-12-25
- 相关：ADR-0049（task_result 验证）、ADR-0052（草稿提炼）、ADR-0053（好奇调度）

## 背景

已验证技能只有 procedure 笔记/任务名的简单步骤，还不能把真实成功任务轨迹回灌到步骤；
好奇提示也缺少主人反馈状态，可能重复提示已经处理/不感兴趣的条目。

## 决策

1. `learning_skills` 增加 `trajectory_refined_at`、`trajectory_refine_ok`。
   只有 status=validated 且至少有两个不同 task_name 的成功 `learning_skill_runs` 才进入
   `skills_needing_trajectory_refinement`。
2. `skill_extract.refine_from_trajectories(note_id)` 读取笔记、当前步骤/适用条件、
   成功 skill_runs 以及对应 `local_task_runs` 的退出码/stdout/stderr 摘要，调用
   `llm.chat_text` 输出严格 JSON（when_to_use/steps/required_tools）。只更新步骤字段；
   不改变 task_names、status、tools allowlist，仍保持 validated 或 trial。
3. 更新时把旧版本写入 `learning_skill_versions` 并 version+1，主人可用既有
   `learning_skill_rollback` 回退（回退仍回到 trial）。
4. host 学习 tick 调用 `maybe_refine_validated`：默认 24h 最多
   `LEARNING_SKILL_REFINE_MAX_PER_DAY=2` 次；成功/失败写
   `learning_runs(trigger='skill_refine')`；失败标记 24h 重试窗口。
   主人工具 `learning_skill_refine(note_id)` 可强制重新提炼。
5. 好奇提示（`learning_curiosity_runs`）主人工具
   `learning_curiosity_feedback(run_id,status)` 支持 ready/done/not_interested/snoozed。
   not_interested 同时把对应 interest 候选设为 dormant（30 天），不删除；done/snoozed
   只改提示状态，不产生外部动作。`learning_curiosity_prompts` 展示状态。
6. `maybe_refine_validated` 和好奇反馈不调用 local_task_run、不新增任何外部动作或
   工具权限；本地任务执行仍只由主人 local 场景的 local_task_run 触发。

## 后果 / 限制

- 成功后技能可自动积累一版基于真实任务输出的步骤，旧版本可审计/回滚；
- 轨迹提炼只读摘要，不读任意文件；任务 stdout/stderr 仍由任务器输出上限控制；
- 仍是已验证技能 steps 的再提炼，不是从原始多轮工具调用自动合成新任务技能；
- 好奇提示没有自动研究/执行，not_interested 只影响候选状态。
