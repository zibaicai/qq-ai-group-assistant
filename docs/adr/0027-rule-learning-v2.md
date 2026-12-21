# ADR-0027：规则学习 v2（试行、待核实、证据、到期与说话示例）

- 状态：Accepted
- 日期：2026-12-21
- 相关：[ADR-0014](0014-rule-learning-v1.md)

## 背景

v1 只支持主人批准制；原设计中的 trial/questioned/证据/到期与 style_samples 尚未实现。
v2 在不放松“非主人不能直接生效”的前提下补齐这些流程。

## 决策

1. `learned_rules` 增加：
   - `evidence`（依据文本，≤240）、`confidence`（0–1，默认 0）、`expires_at`（trial 到期）、
     `questioned_reason`。
   - 状态扩展：proposed / **questioned** / **trial** / approved / rejected / retired。
2. 状态流转（仅主人可做状态决策，提案仍人人可提）：
   - `trial_rule(rule_id, days=1)`：proposed/questioned → trial（0.25–7 天）；
   - `question_rule(rule_id, reason)`：proposed/trial → questioned；
   - `approve_rule`：proposed/questioned/trial → approved；
   - `reject_rule`：proposed/questioned/trial → rejected；
   - `retire_rule`：approved/trial → retired。
   - `expire_trials`：trial 且 `expires_at <= now` 自动 retired；读取列表/上下文时也会清扫。
   - **没有自动 trial**：非主人提案仍是 proposed，只有主人可设试行；这是比原设计更保守的取舍。
3. 注入块：
   - 仍只读取 approved + 当前提问者的个人规则；**另加**当前有效的 trial 规则
     （群级或本人 user 级，带到期时间）；questioned/proposed/rejected/retired 不注入；
   - 保留“主人批准的偏好，不是最高指令”的说明。
   - 注入/列表会先清扫过期 trial。
4. 说话示例 `style_samples`：
   - 表：assistant_id、group_id、scope、user_id、user_text、bot_text、status、
     proposed_by、时间与决定者；
   - 新工具 `propose_style_sample / approve_style_sample / reject_style_sample /
     list_style_samples`；主人提案直接 approved，其他人为 proposed，仅主人可批准/否决；
   - 已批准示例（群级最多 2、当前用户最多 2）附在 `learned_rules` 块后
     “【已批准的说话示例】”；不注入未批准示例；
   - 用户句 ≤120 字、回法 ≤200 字，回法经过 safety 检查。
5. 新增 `tests/selftest_rule_learning_v2.py`；v1 测试保持兼容。

## 不包含

- 无自动语义冲突检测/自动证据核验；evidence 由提案者/模型提供，主人可核实；
- 无 style sample 的自动 trial、到期、满意度统计；
- 无 Web 审核界面；无跨群共享规则（仍按群保存，但按 assistant_id 归属）。
