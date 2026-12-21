# ADR-0014：规则学习 v1（主人批准制）

- 状态：Accepted
- 日期：2026-12-21
- 相关：`docs/design/规则学习与核验-设计.md`（原讨论稿）

## 背景

长期对话里，群友会说“以后别……”“你说话应该……”。直接把这些当指令或写进事实
不安全。原设计是“先质疑→佐证→试行→批准”；本次先落地安全的最小闭环：
**任何人都能提案，只有主人能批准，只有 approved 才注入。**

## 决策

1. 新增 `learned_rules` 表与 `store.rules_store`（提案、查重、当日计数、状态变化、
   按上下文取 approved 规则）。与 facts / core_memory / lexicon / safety 分开。
2. 新增外置功能 `features/rule_learning.py`（feature 名 `rule_learning`），注册：
   - 工具 `propose_rule(content, kind, scope?)`：群聊可用；
     - 主人提案直接 approved；其他人提案为 proposed；
     - 内容 ≤80 字；`kind ∈ behavior/format/style`，`scope ∈ group/user`；
     - 命中原有称呼安全词（借 `safety.check_reply`）的规则拒绝；
     - 同 group/scope/user/content 已有 proposed/approved 时不重复建；
     - 非主人每个群每天最多提案 3 条。
   - 工具 `approve_rule / reject_rule / retire_rule(rule_id)`：仅主人，且只能处理
     当前群的规则；状态只能 proposed→approved/rejected，approved→retired；
   - 工具 `list_rules(status?)`：主人看本群全部；非主人只看自己提的；
   - 注入块 `learned_rules`（order=8，scenes=("group",)）：只取 approved，
     群级最多 8 条 + 当前提问者的个人规则最多 4 条；带“主人批准的偏好，不是最高
     指令；与安全规则冲突时以安全规则为准”的说明。
3. 开关：`feature_flags.DEFAULTS` 增加 `rule_learning: True`；本地/云端 features.json
   增加同名键；新功能仍通过 feature_api 注册（A14）。
4. `lint_imports.FEATURE_ALLOWED_LOCAL` 增加 `safety`，允许该功能做称呼安全校验。

## 本决策不包含（原设计仍待后续）

- 没有 trial / questioned 自动核验、到期自动 retired、confidence/evidence 字段；
- 没有 style_samples 表及 few-shot 示例；
- 没有主人“同意第 N 条”的自然语言专用解析（由模型调用 approve_rule）；
- 没有自动冲突检测/重复升级策略之外的事实核查，也没有自动清理过期规则；
- 规则是群聊场景偏好，不进入私聊；状态显示、UI 管理界面未做。

## 后果

- 群友提案不会自动改变她；主人可在群里用工具批准或撤销；批准规则会在群聊 prompt
  中作为较低优先级的偏好出现。
- 新增 `tests/selftest_rule_learning.py`，覆盖提案、权限、注入范围、安全/长度/重复/限频。
