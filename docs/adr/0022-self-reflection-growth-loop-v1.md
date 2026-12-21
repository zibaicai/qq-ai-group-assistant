# ADR-0022：自我反思成长闭环 v1（主人确认制）

- 状态：Accepted
- 日期：2026-12-21
- 相关：[ADR-0007](0007-self-core-v1.md)、[ADR-0008](0008-owner-confirmed-self-update.md)

## 背景

已有自我档案与主人直接更新的 `update_self`，但没有“经历 → 反思 → 提议 → 主人确认”
的成长流程，也没有自我变更历史和回滚。直接让模型自改会违反 B4；只有手动编辑又不像成长。

## 决策

1. 新增两张表：
   - `self_reflections`：单字段自我更新提案；保存 base_value（提案时的当前值）、
     proposed_value、reason、evidence、status(proposed/approved/rejected)、提案/决定者与时间；
   - `assistant_self_history`：每次有效修改的 old_value → new_value、reason、reflection_id、
     changed_by、时间。旧库无这些表时自动创建。
2. `self_profile.save_value` 增加仅关键字参数 `reason / reflection_id / changed_by`；写入成功且
   值发生变化时记一条历史。直接 `update_self` 也记历史（reason=主人直接更新）；旧调用兼容。
3. 新增“仅主人私聊”的自我反思工具链（`tooling/tools/self_reflection.py`，均 runtime 检查
   `ctx.is_owner` 且 `scope=("private",)`）：
   - `reflect_self(days=30)`：收集最近日记、里程碑、教训、近期自我变更作为素材，并提醒
     “只是素材，不要因为一次情绪改自己”，不会自动改任何字段；
   - `propose_self_update(field, value, reason, evidence)`：只创建待确认提案，不立即生效；
     同字段已有 pending 提案时拒绝重复提案；
   - `approve_self_update(proposal_id)`：仅主人批准；若字段当前值已不等于提案 base_value，
     视为过期、不应用（防止覆盖后来变更）；
   - `reject_self_update(proposal_id)`、`list_self_updates(status?)`；
   - `list_self_history(field?, limit?)`、`rollback_self_update(history_id)`：
     仅当当前值仍等于那次变更后的值才允许回滚，回滚本身也记历史。
4. **本轮只做主人触发**：没有后台自动反思调度、自动提案或自我改写；也没有版本历史 UI。

## 后果

- 成长闭环成形：主人让助手复盘 → 助手调用 reflect_self 看最近经历 → 如需改变，提出提案 →
  主人批准/拒绝 → 生效并留下历史，可回滚。
- 新增 `tests/selftest_self_reflection.py`；`selftest_self_profile` 清理历史/提案表。
- 自我直接更新继续保留，但有历史；所有工具与提案都按当前 `ASSISTANT_ID` 归属。
