# ADR-0032：可分享记忆层与场景可见性（跨群提炼记忆 v1）

- 状态：Accepted
- 日期：2026-12-22
- 相关：[ADR-0025](0025-memory-ownership-boundary.md)、[ADR-0026](0026-memory-recall-v3.md)

## 背景

ADR-0025 之后，助手价值记忆按 `assistant_id` 归属，但读取层面群聊只读当前群，
旧群原文仅在主人私聊可跨群查。现实需求是：主人认为某件见闻/经验“不分群”，
可以在 B 群被自然想起，同时不暴露 A 群的群号、成员、原话和个人事实。

因此区分 **来源（episode/log）** 与 **助手自己的提炼记忆**：来源留在原场景，
提炼后的 shareable 记忆才允许跨场景读取。

## 决策

1. 新增 `shared_memories` 表（按 assistant_id 归属）：
   - 文本 `text`、`tags`、来源 `source_group_id/source_type/source_id`（内部审计用）；
   - `allowed_group_ids`：空=所有群可读；非空=仅列出的群可读；
   - `status`（approved/retired）、`created_by/created/updated`。
2. 新增主人工具（scope=group/private，handler 强制主人身份）：
   - `add_shared_memory(text, tags?, allowed_group_ids?)`：只接收**脱敏后的概括**；
     拒绝明显链接、@、邮箱、群号/QQ、长数字/手机号；来源群自动取当前群；
   - `manage_shared_memory(action=list|retire|set_groups, memory_id?, allowed_group_ids?)`：
     仅主人私聊可用（避免来源群/管理列表在群里被念出）；列出、撤回、修改允许群。
   - 不做自动提升：只有主人明确要求时才写入；没有从日记/原文自动变成 shareable 的通道。
3. 召回：
   - `memory_recall.search_shared` 只读 approved 的 shareable；群聊传入当前群按
     allowed 列表过滤，主人私聊跨场景（target=None）可读全部；
   - `memory_activation.recall_block` 在保留原场景检索之外，对所有场景追加 shareable 候选；
     权重 1.08，最多仍 4 条；无匹配时自然不注入；
   - `search_memories`（主人统一手动检索）加入 shareable；可按 source_group_id 过滤；
   - `render_memory_hits` 对 shareable 显示“可分享记忆”+时间，**不显示来源群/说话人**；
     块尾提醒它是二手经验、不能声称亲历、不能补写来源人或原话。
4. 没有改变：`group_log`/`messages`/`diaries`/`milestones`/`facts`/`lessons`/图片索引的
   场景/主人/用户权限；原文仍只当前群或主人私聊可查；其他成员个人事实不跨群。
5. 新增 `tests/selftest_shared_memory.py`。

## 不包含 / 风险

- 脱敏校验是明显模式（链接/ID/QQ 等）的底线，不是语义隐私审核；主人/模型仍需判断；
- 目前没有按用户的权限拓扑、按记忆逐条审批流或 UI；只有 owner 显式写入 + 允许群控制；
- 没有跨场景自动提炼/自动写入；时间过滤按 shareable 的沉淀时间 `created`，非原事件时间；
- 没有向量检索；shareable 仍是小规模 LIKE + 标签匹配。
