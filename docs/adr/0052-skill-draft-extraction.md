# ADR-0052：技能草稿自动结构化提炼

- 状态：Accepted
- 日期：2026-12-25
- 相关：ADR-0044、ADR-0049、ADR-0050

## 背景

自动技能草稿（ADR-0050）此前把 procedure 笔记原文直接作为 steps，太粗，不适合作为
结构化技能。需要从 procedure 笔记、证据链接和反馈中提炼 when_to_use/steps/required_tools，
同时不越过权限：不绑定任务、不自动 validated。

## 决策

1. `learning_skills` 增加 `extracted_at`、`extracted_ok`；`skill_drafts_needing_extraction`
   只返回 status=draft、extracted_ok=0、24 小时内未尝试的草稿。
2. 新模块 `features/learning/skill_extract.py` 用 `llm.chat_text`（二级预算）读取
   procedure 笔记 + situation/evidence + 证据摘录 + 最近反馈，要求严格 JSON：
   `when_to_use`、1–6 条 `steps`、可选 `required_tools`。输出必须通过确定性验证；
   无效/空步骤时记一次失败尝试（24h 后再试），不抛异常；成功只更新 draft 的字段，
   保持 status=draft、task_names 不变、version 不变。
3. host 学习 tick 在 `auto_draft_skills` 后调用 `maybe_extract`：每次最多 1 个 draft，
   24h 最多 `LEARNING_SKILL_EXTRACT_MAX_PER_DAY`（默认 4）次 LLM 调用；
   成功/失败/空结果都写 `learning_runs(trigger='skill_extract')`，含 token/耗时。
4. 主人工具 `learning_skill_extract(note_id)` 可强制重新提炼一个 draft；
   仍然要主人 `learning_skill_prepare` 绑定 task_names 后才可 task_result 验证。
5. 提炼不读/不改自我、规则、项目文件；不调用 local task、不产生对外动作。

## 后果 / 限制

- 自动草稿从“笔记原文”升级为有 when_to_use/steps/required_tools 的结构化草稿；
- 模型输出会被确定性校验；不合格时保留原步骤，不污染已验证技能；
- 尚未自动从多任务轨迹/成功调用日志归纳步骤（目前仍主要依据 procedure 笔记）；
- 任务绑定/权限仍由主人显式 `learning_skill_prepare` 决定。
