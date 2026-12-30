# ADR 索引

架构决策记录（ADR）只追加、不回头改写。要改变已接受的决策，请新增一条 ADR，并在新 ADR 里引用被取代的编号。

| 编号 | 决策 | 状态 |
|---|---|---|
| [0001](0001-external-feature-modules.md) | 外置功能模块与 feature_api | Accepted |
| [0002](0002-central-store-and-feature-flags.md) | 集中式 store 与 features.json 开关 | Accepted |
| [0003](0003-reasoning-budget-and-retry.md) | 推理模型的回复预算与截断重试 | Accepted |
| [0004](0004-zero-third-party-dependencies.md) | 零第三方依赖 | Accepted |
| [0005](0005-private-chat-c2c.md) | QQ 官方 C2C 私聊场景 | Accepted |
| [0006](0006-assistant-capability-scene-boundary.md) | 助手主体、能力与场景解耦 | Accepted |
| [0007](0007-self-core-v1.md) | 助手自我核心 v1 与 scene 声明 | Accepted |
| [0008](0008-owner-confirmed-self-update.md) | 主人确认的自我更新入口与 owner 上下文 | Accepted |
| [0009](0009-cross-scene-group-history-recall.md) | 跨场景群聊历史检索 v1（B3 读层） | Accepted |
| [0010](0010-cue-triggered-memory-activation-v1.md) | 线索触发的群聊记忆激活 v1 | Accepted |
| [0011](0011-scene-policy-v1.md) | ScenePolicy v1 与工具场景策略 | Accepted |
| [0012](0012-multi-source-memory-recall-v2.md) | 多来源记忆召回 v2 | Accepted |
| [0013](0013-extract-c2c-scene-adapter.md) | QQ 官方 C2C 场景适配器抽离 | Accepted |
| [0014](0014-rule-learning-v1.md) | 规则学习 v1（主人批准制） | Accepted |
| [0015](0015-extract-group-scene-adapter.md) | QQ 群聊场景适配器抽离 | Accepted |
| [0016](0016-scene-group-surface-extraction.md) | 群场景专属工具与注入块外置 | Accepted |
| [0017](0017-memory-ownership-v1-facts.md) | 记忆所有权 v1（事实与事实关联归属助手） | Accepted |
| [0018](0018-memory-ownership-v2-group-log.md) | 记忆所有权 v2（群聊日志归属助手） | Accepted |
| [0019](0019-memory-ownership-v3-messages-summaries.md) | 记忆所有权 v3（对话消息与摘要归属助手） | Accepted |
| [0020](0020-memory-ownership-v4-episodic.md) | 记忆所有权 v4（情景记忆归属助手） | Accepted |
| [0021](0021-memory-ownership-v5-core-rules.md) | 记忆所有权 v5（核心记忆与已批准规则） | Accepted |
| [0022](0022-self-reflection-growth-loop-v1.md) | 自我反思成长闭环 v1（主人确认制） | Accepted |
| [0023](0023-memory-ownership-v6-media-memory.md) | 记忆所有权 v6（图片索引与表情包发送记录） | Accepted |
| [0024](0024-memory-ownership-v7-relations.md) | 记忆所有权 v7（称呼、别名与群内关系状态） | Accepted |
| [0025](0025-memory-ownership-boundary.md) | 记忆所有权边界（助手记忆与场景共享/运维数据） | Accepted |
| [0026](0026-memory-recall-v3.md) | 记忆召回 v3（教训/图片、相对时间与统一手动检索） | Accepted |
| [0027](0027-rule-learning-v2.md) | 规则学习 v2（试行、待核实、证据、到期与说话示例） | Accepted |
| [0028](0028-stickers-p1.md) | 表情包 P1（检索/预览/发送、工具图片回传、自动标注） | Accepted |
| [0029](0029-stickers-p2-feedback-vector.md) | 表情包 P2（群内反馈学习与轻量本地向量检索） | Accepted |
| [0030](0030-stickers-p2-group-candidates.md) | 表情包 P2（群图片自动候选与审核入包） | Accepted |
| [0031](0031-secondary-llm-budget.md) | 二级 LLM 调用统一预算与重试 | Accepted |
| [0032](0032-shareable-memory-visibility.md) | 可分享记忆层与场景可见性（跨群提炼记忆 v1） | Accepted |
| [0033](0033-group-addressing-triggers.md) | 群聊唤醒分层（@ / 直呼 / 灰区 / 随机主动） | Accepted |
| [0034](0034-search-budget-v2.md) | 检索预算 v2（任务分档、批量查询与真实上限提示） | Accepted |
| [0035](0035-host-service-api-v1.md) | 主机服务 API v1（助手本体不依赖 QQ/DSH） | Accepted |
| [0036](0036-host-service-standalone.md) | 主机服务独立常驻进程（第二阶段） | Accepted |
| [0037](0037-host-delegate-scene-reply.md) | 场景适配器委托主机服务核心回复（第三阶段） | Accepted |
| [0038](0038-host-reply-actions-ack.md) | 主机聚合回复后处理、媒体动作与 ACK（第四阶段） | Accepted |
| [0039](0039-scene-registry.md) | 场景注册表与适配器元数据（第五阶段） | Accepted |
| [0040](0040-local-terminal-adapter.md) | 本机终端场景适配器 host-cli（第六阶段） | Accepted |
| [0041](0041-dsh-meme-sticker-import.md) | 导入 dsh-meme 图库并借鉴其元数据/检索设计 | Accepted |
| [0042](0042-handoff-race-fix.md) | handoff 延迟交叉修复（默认关闭 + 两段确认） | Accepted |
| [0043](0043-learning-layer-v1.md) | 学习层第一阶段：软笔记、后台 dreaming 与按需召回 | Accepted |
| [0044](0044-learning-growth-system-v2.md) | 学习成长体系 v2：助手所有、场景无关、可验证的成长（设计定稿，待实施） | Accepted |
| [0045](0045-learning-scheduler-host-service.md) | 学习调度迁到 host_service（数据库级租约） | Accepted |
| [0046](0046-self-reflection-autonomous-growth.md) | 自我叙事与目标的有意反思微调（部分取代 ADR-0022） | Accepted |
| [0047](0047-local-task-capability-proposal.md) | 本机任务执行能力（主人已批准，由 ADR-0048 落地） | Accepted |
| [0048](0048-local-task-runner-v1.md) | 受限本机任务执行器 v1（local 主人、固定模板、无 shell、审计） | Accepted |
| [0049](0049-skill-task-validation.md) | 技能任务结果验证 v1（task_result → validated；连续失败退役/版本回滚） | Accepted |
| [0050](0050-learning-maintenance-and-curiosity.md) | 学习维护、自动技能草稿与好奇队列（近似去重/矛盾暂停/周摘要） | Accepted |
| [0051](0051-unified-learning-recall.md) | 学习笔记并入统一召回块（learning_recall provider，不再独立 slot） | Accepted |
| [0052](0052-skill-draft-extraction.md) | 技能草稿自动结构化提炼（LLM JSON → draft，不绑任务/不 validated） | Accepted |
| [0053](0053-curiosity-scheduler.md) | 好奇队列受控探索调度（每周内部提示，无工具/无对外动作） | Accepted |
| [0054](0054-skill-trajectory-refine-and-curiosity-feedback.md) | 成功任务轨迹再提炼（保留验证状态/版本）+ 好奇提示主人反馈 | Accepted |
| [0055](0055-conflict-review-and-unified-ranking.md) | 同主题 LLM 矛盾复审 + memory/learning 统一跨来源排序 | Accepted |
| [0056](0056-skill-binding-suggestions-and-learning-metrics.md) | 技能任务绑定建议（只建议不授权）+ 周指标与长期回归 | Accepted |
| [0057](0057-unified-message-assets.md) | 统一群消息与通用附件模型（消息完整性计数 + message_assets + 兼容层） | Accepted |
| [0058](0058-local-task-safety-hardening.md) | 本机任务安全前置修补（workspace 拒绝、token 前提、任务输出不进后台） | Accepted |
| [0059](0059-controlled-curiosity-research-v1.md) | 受控好奇研究 v1（逐张票据、仅只读已有 web 工具、结果只 candidate） | Accepted |
| [0060](0060-local-task-sandbox-tiers.md) | 本机任务沙箱分级（Windows Job Object 已实施；其余 Tier 1/2 待做） | Accepted（部分） |
| [0061](0061-dedicated-autonomous-host-mode.md) | 专用主机自主模式 v1（owner-only 通用 exec/文件/审计，默认关闭） | Accepted |
| [0062](0062-scene-agnostic-context-assembly.md) | 场景无关上下文装配（B5；scene provider + ambient_context；本地 session 过滤） | Accepted |
| [0063](0063-document-layering.md) | 文档分层与入口去重（规范/决策/设计/状态） | Accepted |
| [0064](0064-local-task-isolation-capability-declaration.md) | 本机任务隔离真实边界与模板安全元数据（Tier 0；Tier 1/2 仍待条件） | Accepted |
| [0065](0065-host-autonomy-safety-hardening.md) | 专用主机自主模式安全前置与进程清理硬化 | Accepted |
| [0066](0066-identity-seed-growth-ledger.md) | 身份种子、成长账本与自我修订分层 | Accepted（核心已实施；签名/外部锚定待接入） |
| [0067](0067-history-visibility-and-retention.md) | 群聊历史可见性、补充背景与保留审计 | Accepted |

新增 ADR 时复制 [template.md](template.md)。
