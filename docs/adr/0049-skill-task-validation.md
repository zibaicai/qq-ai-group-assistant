# ADR-0049：技能任务结果验证 v1

- 状态：Accepted
- 日期：2026-12-25
- 相关：ADR-0044（学习成长 v2）、ADR-0047（本机任务能力批准）、ADR-0048（受限任务执行器）

## 背景

ADR-0048 提供了退出码/stdout/stderr 等客观任务结果，但还没有把结果接到 procedure 笔记
与结构化技能。ADR-0044 要求技能 validated 只来自客观结果，不能拿 web 搜索是否返回
结果或模型自评冒充验证。

## 决策

1. 技能仍是 `kind=procedure` 笔记的结构化升级：`learning_skills.note_id UNIQUE`，
   保存 when_to_use、steps_json、required_tools、task_names、status、version。
   `learning_skill_versions` 在 prepare 更新/回滚前保存旧版本；主人可 rollback（回到 trial）。
2. 主人工具 `learning_skill_prepare(note_id, task_names, when_to_use?, steps?)` 把
   procedure 笔记绑定到主人**预授权**的本地任务模板名（task_names）。新准备/重新绑定
   只置为 trial；不自动 validated。
3. 本地任务器（ADR-0048）在成功/失败/超时审计写入后调用
   `learning_store.record_task_outcome`；对绑定该 task_name 且状态为
   draft/trial/validated 的技能：
   - 写 `learning_skill_runs`（success/failure 与 local_task_run id/证据）；
   - 写 `learning_feedback(actor_type='task_result', helpful/harmful)`；
   - 任务被拒绝/配置无效不进入任务结果反馈。
4. 通用 trial 的负反馈规则只把 owner/system 立即当负；task_result 失败不单独触发
   通用 trial 立即退役，由技能规则处理连续失败。一次 task_result 成功可使 running
   trial 由 `refresh_trials` 转 active（已有客观正向逻辑）。
5. `refresh_skills`（host 学习 tick 调用）：
   - 至少两个**不同 task_name** 的成功客观结果，且没有主人纠正、笔记未退役 →
     技能 `validated`（笔记保持 active；validated 只在技能层）；
   - 最近两次技能结果都非 success（失败/超时）→ 技能 retired，笔记 retired；
   - 出现主人 corrected/harmful 反馈 → 技能 retired；
   - 退役/已验证状态都不自动重建，需主人重新 prepare 或恢复笔记。
6. 自主性边界：技能绑定任务名是主人权限/配置决定（learning_skill_prepare），
   模型不能自行新增工具权限或执行任意任务；任务仍只能经 ADR-0048 local_task_run 运行。

## 限制 / 后续

- 技能初始 steps 由主人/工具提供或使用 procedure 笔记文本；尚无自动从多任务轨迹
  提炼结构化步骤。
- task_name 不同即视为不同任务类型；若未来跨场景，可再加 scene/type 维度。
- validated 仅表示通过了绑定任务的成功结果；不是通用安全/质量保证。
- 无 OS 沙箱（ADR-0048 限制保持）；主人必须只绑定可信任务。
