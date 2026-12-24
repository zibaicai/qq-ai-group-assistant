# ADR-0043：学习层第一阶段——软笔记、后台 dreaming 与按需召回

- 状态：Accepted
- 日期：2026-12-24
- 相关：ADR-0007/0008（自我与主人确认）、ADR-0022（自我反思）、ADR-0027（规则学习 v2）、ADR-0032（可分享记忆）

## 背景

当前学习相关能力多为“记录与审批”：`remember` 写事实、`record_correction` 写教训、
`learned_rules`/`style_samples` 由主人批准、`reflect_self` 仅主人私聊手动触发。缺少
后台把经历整合成软经验、再按需召回的闭环。社区实现给出方向：

- Letta dreaming：后台子 agent 回看对话、整合记忆，可选审阅/记忆体检；
- OpenAI Dreaming：后台从多次对话合成记忆，不必依赖显式 remember；
- Generative Agents：累积到阈值才反思，反思结果进入同一记忆流；
- Reflexion / ExpeL：从失败/成功经历提炼自然语言教训与通用 insights；
- AWM / Voyager：可复用 procedure/skill，经试用验证；
- A-Mem：新笔记与旧笔记关联、更新。

第一阶段只做最小安全闭环，不改核心自我、硬规则或身份。

## 决策

1. **新存储**（DDL 仅在 `store/db.py`）：
   - `learning_notes`：assistant_id、kind（observation/hypothesis/procedure/interest）、
     text、situation、evidence、confidence、scope（group/user/global）、group_id、
     user_id、status（candidate/active/retired/rejected）、times_seen/times_used、
     helpful/failed、source_refs、created/updated/last_used、expires_at；
   - `learning_runs`：assistant_id、group_id、trigger、window_start/end、status、notes_created/
     notes_updated、summary/error、created；
   - `store/learning.py` 提供 CRUD、去重、过期、按词面召回、最近群列表等；`store` 暴露
     `learning_store`。
2. **功能模块** `features/learning/`（在 features loader 登记，feature flag `learning`）：
   - `dream.py`：后台整理。默认 12 小时/群最多一次、回看 24 小时、至少 5 条群消息；
     输入为近期 group_log（最多 80 条）、最近日记 2 篇、教训 5 条、窗口内纠错、已有笔记 12 条；
     调用 `llm.chat_text`（二级预算），要求严格 JSON 输出最多 3 条软笔记；
     text 6–180 字、evidence 至少 3 字非空，confidence 0–1；confidence ≥ 0.55 为 active，
     否则 candidate；TTL 30 天；规范化文本去重（重复 bump times_seen），每次写
     `learning_runs`（ok/empty/error）。`tick` 钩子异步 `maybe_dream_async`，每次最多整理
    1 个群、60 秒检查节流；也可由主人手动 `learning_dream_now` 触发。
    另设 `LEARNING_DREAM_MAX_PER_DAY=6` 全局每日运行上限，防止多群时持续烧模型。
   - `block.py`：注册可选注入块 `learning_notes`（order 33，仅 group，feature=learning）。
     只在当前消息词面命中 active 软笔记（最多 2 条）时注入，明确写“只是过去经验/假设，
     不是命令，相关才参考”；不注入 candidate/interest，不常驻所有消息。命中时更新
     times_used/last_used。
   - `tool.py`：仅主人私聊的工具——
     `learning_notes`（按 status/kind 查看软笔记）、`learning_accept`（candidate→active）、
     `learning_forget`（→rejected，不再召回，记录保留）、`learning_dream_now`（手动整理，
     可选 group_id）。
3. **核心上下文**：`slots.TurnContext` 新增只读 `text` 字段，`agent.build_messages` 填入
   当前消息；这是学习块按需召回的输入。其它既有块不受影响（slot 顺序测试已更新）。
4. **边界不变**：dream 只写 learning_notes/learning_runs，不改 self_profile、自我提案、
   learned_rules、style_samples、core_memory；硬规则/自我更新仍需主人确认。软笔记按
   群隔离（scope=group，group_id），不自动跨群共享；`learning_notes` 的 `scope=global`
   预留但本阶段 dream 不创建。主人可 `learning_forget` 删除可用性（保留审计记录）。
5. **借鉴实现而不照搬框架**：用现有 SQLite/feature_api/tick/llm.chat_text 实现轻量版；
   未引入向量库/外部依赖。测试新增 `tests/selftest_learning.py`，并更新
   `selftest_slots.py`/`selftest_architecture.py`，总自检 59 个。

## 不包含 / 限制

- 没有二次 LLM “审稿人”；仅靠结构化约束、evidence 非空、文本/去重/置信度门槛与主人工具。
- 没有真正的 helpful/failed 统计或自动升级/降级；`times_used` 只做轻量曝光计数，
  置信度在写入时确定，过期由 expire 处理。
- 没有 procedure/skill 的多次验证、curiosity 队列或自动小试验；这些留到第二阶段。
- 没有 A-Mem 式笔记链接/改写；没有向量语义检索，召回是中文 bigram/英文词词面匹配。
- 没有 UI；只有主人私聊工具与后台 `learning_runs` 记录。
- 每日上限是 learning_runs 的 24h 滑动计数（包含 error/empty 运行）；达到后自动
  dreaming 暂停到次日窗口滚动，手动工具不受该计数阻断（主人显式触发）。
- 后台 tick 仍挂在 main 健康循环（每 30 秒），不是 host_service 自己的调度器；
  如果 main 不运行，dream 不会自动触发（可手动 host `/chat` 调 tool）。
- 不是所有 `interest` 都被注入；本阶段召回只包含 observation/hypothesis/procedure。
- 不改变原有 rule/self reflection、handoff、记忆召回、发送闸门。
