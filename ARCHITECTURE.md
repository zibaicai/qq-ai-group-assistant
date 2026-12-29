# 架构约束与不变量

这是本仓库**架构硬约束的单一事实来源**。`README.md` 只做概述，`CONTRIBUTING.md`
说明协作流程；规则的定义、编号和强制方式以本文件为准。

- 决策背景：`docs/adr/`
- 功能设计/行为规格：`docs/design/`
- 给编码代理的入口：`AGENTS.md`
- 可执行检查：`lint_imports.py`、`tests/selftest_*.py`、`run_tests.py`

规则编号与代码报错一致；改动规则前先读「如何修改规则」。

## 1. 分层

| 层 | 模块 | 说明 |
|---|---|---|
| L0 平台 | `transport/`、`onebot.py`、`wsclient.py`、`netx.py`、`config.py`、`caps.py`、`health.py` | 网络、协议、配置、能力声明，不依赖业务 |
| L1 领域/存储 | `store/`、`persona.py`、`self_profile.py`、`slots.py`、`feature_flags.py`、`llm.py` | 数据、自我、上下文、人格、开关、模型调用 |
| L2 服务 | `identity.py`、`roster.py`、`social.py`、`search.py`、`media.py`、`alerts.py`、`proactive.py`、`sync.py` | 可复用业务服务 |
| L3 编排 | `agent.py`、`blocks.py`、`tooling/`、`feature_api.py` | 模型循环、提示块、工具、功能扩展点 |
| L4 组成 | `main.py` | 进程入口、事件调度、发送回复、定时任务 |
| 外置功能 | `features/` | 通过 `feature_api` 挂接到 L3，只能依赖下层 |
| 运维/测试 | `lint_imports.py`、`run_tests.py`、`backup_cloud.py`、`scripts/` | 不参与运行时依赖图 |

依赖方向只能从上往下。`features/` 允许的本地依赖仅限：
`config, feature_api, feature_flags, llm, netx, caps, media, store, transport,
slots, persona, tooling.spec`。不允许依赖 `agent / blocks / main / tooling` 的其它
模块，也不允许跨功能 import。

核心文件保持平铺（见 ADR-0001）；根目录每个 `.py` 必须在 `lint_imports.ROOT_ALLOWED`
登记，否则 lint 直接报错。

## 1b. 主体边界（评审红线 B1–B4）

长期目标是培养一个持续存在的助手，而不是某个群的功能附件。场景只给她提供经历和
接口，不拥有她的身份。完整决策见 [ADR-0006](docs/adr/0006-assistant-capability-scene-boundary.md)。

| 编号 | 规则 | 强制方式 |
|---|---|---|
| B1 | 能力/工具不依赖场景：不 import 场景专用模块，不按 `group_id` / `is_private` / 频道类型写业务分支；场景差异用契约字段或声明式策略表达 | 评审（迁移期） |
| B2 | 场景只做适配：触发规则、群信息、场景权限、格式、表情包场景等归场景适配器；场景组合能力，不复制能力实现 | 评审（迁移期） |
| B3 | 记忆属于助手，场景是访问维度：新记忆以助手为所有者，带场景/时间/人物/可见性标签；不得再拿 `group_id` 当长期记忆的永久所有者主键 | 评审 + 迁移评审（迁移期） |
| B4 | 核心自我慢变：身份、价值观、边界、自我叙事只由有意反思或主人确认修改；场景不能靠一次聊天改写 | 评审（迁移期） |
| B5 | 场景上下文契约：触发策略与上下文策略分开；场景背景由 scene adapter/provider 通过统一契约提供，核心 agent 不得按 QQ/group/私聊/本地等场景名新增分支或直接查某个场景的消息表；背景是不可信上下文，不能自动触发回复，只进入本次模型调用 | `selftest_scene_context_contract`、`selftest_context_v1` + 评审（核心分支需新 ADR） |

- B5 设计与决策依据：[场景上下文装配](docs/design/场景上下文装配.md)、[ADR-0062](docs/adr/0062-scene-agnostic-context-assembly.md)。
- B1–B4 是**方向性红线**，不是已自动化的 lint；目前在领域模型迁移前以评审和
  AGENTS.md 约束。新增代码不得扩大旧债务；触及旧模块时优先抽出场景适配器。
- 已知迁移债务：`group_id` 主导的记忆表、C2C 合成群、`feature_api`/agent 的
  `is_private` 兼容入口；群专用工具/核心块已外置到 `scene_group_tools.py` /
  `scene_group_blocks.py`。见 ADR-0006「关于现有代码」。
- 不要把这些旧实现当成新功能的模板；未来领域模型目标为 `self / memory /
  capabilities / scenes`（概念名，不要求现在建目录）。
- 第一阶段的落地：`assistant_self` 表 + `self_profile.py` 的【自我档案】块跨场景注入；
  块用 `slots.Block.scenes` 声明适用场景（feature_api 不再按 `is_private` 一刀切）。
  细节见 [ADR-0007](docs/adr/0007-self-core-v1.md)。
- B3 的第一阶段读层已落地：`memory_recall.py` + 仅主人私聊的 `search_group_history`
  可跨群检索保留中的 `group_log`（见 [ADR-0009](docs/adr/0009-cross-scene-group-history-recall.md)）；
  B3 的存储所有权迁移 v1 已开始：`facts`/`fact_links` 已带 `assistant_id` 所有者并按它
  隔离读写（见 [ADR-0017](docs/adr/0017-memory-ownership-v1-facts.md)）；`group_log` 也已按
  `assistant_id` 归属（见 [ADR-0018](docs/adr/0018-memory-ownership-v2-group-log.md)）；
  `messages`/`summaries` 已按 `assistant_id` 归属（见 [ADR-0019](docs/adr/0019-memory-ownership-v3-messages-summaries.md)）；
  `diaries`/`milestones`/`corrections`/`lessons` 已按 `assistant_id` 归属（见
  [ADR-0020](docs/adr/0020-memory-ownership-v4-episodic.md)）；
  `core_memory`/`learned_rules` 已按 `assistant_id` 归属（见
  [ADR-0021](docs/adr/0021-memory-ownership-v5-core-rules.md)）；`image_index`/`sticker_sends`
  已按 `assistant_id` 归属（见 [ADR-0023](docs/adr/0023-memory-ownership-v6-media-memory.md)）；
  `addresses`/`user_aliases`/`social` 已按 `assistant_id` 归属（见
  [ADR-0024](docs/adr/0024-memory-ownership-v7-relations.md)）；`members`/`lexicon`/
  `name_stats` 等为**场景级共享上下文**，`search_cache`/日志/`files` 等为运维数据，
  不再纳入助手所有权迁移（见 [ADR-0025](docs/adr/0025-memory-ownership-boundary.md)）。
- 线索激活 v1：`memory_activation.py` 在当前消息命中回忆线索时自动注入最多 4 条
  `group_log` 候选原文（`recalled_history` 块）；群聊只查当前群，主人私聊可跨群，
  非主人私聊不激活（见 [ADR-0010](docs/adr/0010-cue-triggered-memory-activation-v1.md)）。
- 多来源召回 v2：上述激活同时检索日记、里程碑、当前有效事实；统一 hit 与出处见
  `memory_recall.search_knowledge/render_memory_hits`（见 [ADR-0012](docs/adr/0012-multi-source-memory-recall-v2.md)）。
- 召回 v3：教训/图片 caption 已进入自动和手动检索，支持常见中文相对日期范围；
  主人私聊新增统一工具 `search_memories`（见 [ADR-0026](docs/adr/0026-memory-recall-v3.md)）。
- 可分享记忆 v1：`shared_memories` 只存主人确认的脱敏见闻/经验；群聊可跨场景召回，
  `allowed_group_ids` 可限定允许群；原文/群级事实/个人事实仍按场景隔离，渲染不展示来源群
  （见 [ADR-0032](docs/adr/0032-shareable-memory-visibility.md)）。
- 群聊唤醒分层：`addressing.py` 区分 @/直呼/灰区/无名字；明确直呼走正常对话并有独立
  60 秒短冷却，不再被随机主动 30 分钟冷却拦掉；灰区与随机仍由 `proactive` 的 PASS 把关，
  @ 不改变对话 mode（见 [ADR-0033](docs/adr/0033-group-addressing-triggers.md)）。
- 检索预算 v2：普通消息仍默认 2 次/轮；对比/多对象/评测等研究型消息自动提高到
  `SEARCH_RESEARCH_MAX_PER_MESSAGE`（默认 8）；新增 `web_search_many` 批量查询（最多 5 条）
  逐条计预算；超限文案改为“本轮检索次数已用完，让用户回复继续查”（见
  [ADR-0034](docs/adr/0034-search-budget-v2.md)）。
- 主机服务 API v1：`host_service.py` 在 `127.0.0.1:18081` 暴露助手本体的本机 JSON
  接口（status/self/共享记忆只读/表情只读/本机对话），不依赖 QQ/DSH；表情读取通过
  `feature_api` 的 `host_stickers` 提供者，核心不 import features。主机服务现为独立
  常驻进程（本地 start_host.bat / 云端 systemd），main 不再内嵌；两进程共享 SQLite
  使用 WAL + busy_timeout；QQ 适配器尚未完全委托（见
  [ADR-0035](docs/adr/0035-host-service-api-v1.md)、[ADR-0036](docs/adr/0036-host-service-standalone.md)）。
- 场景回复委托：QQ 群/私聊 `flush` 通过 `host_client.run_agent` 调用独立主机
  `/host/v1/scene/reply`（`HOST_DELEGATE=1` 时），触发/合并/发送/表情回复钩子仍在
  适配器；host 临时装载场景 caps。`send_sticker` 的待发送队列跨进程落 SQLite
  `sticker_send_queue`，由适配器 `take_queued_send` 原子取出（见
  [ADR-0037](docs/adr/0037-host-delegate-scene-reply.md)）。
- 主机回复后处理与动作回执：群聊 `/scene/reply` 在主机内执行 `feature_api.process_reply`，
  返回结构化媒体动作；适配器发送成功后 POST `/scene/ack`，主机才调用 `on_sent`
  （表情发送记录）。本地/回退路径仍本地执行回复钩子。见
  [ADR-0038](docs/adr/0038-host-reply-actions-ack.md)。
- 场景注册表：host_service 提供 `/host/v1/scene/register` 与 `/host/v1/scenes`；
  QQ 适配器启动时登记名称/平台/能力/场景，`/scene/reply` 自动刷新 last_seen 和 calls，
  未注册 adapter 首次回复自动补登记。注册表为 host 进程内存态（见
  [ADR-0039](docs/adr/0039-scene-registry.md)）。
- 本机终端场景：`host_cli.py` 注册 `host-cli`（platform=host-cli，scenes=["local"]），
  通过 `/host/v1/chat` 与主机文本对话；是首个不依赖 QQ/DSH 的场景适配器（见
  [ADR-0040](docs/adr/0040-local-terminal-adapter.md)）。
- dsh-meme 素材与检索借鉴：`scripts/import_dsh_meme.py` 将内置大肥鱼 24 张 +
  猫鲸 CC0 64 张转为 manifest；保留许可/来源/caption/keywords/use_when/情绪桶；
  包级模板词去噪、简短标签优先、口语同义词桥接进入现有检索。见
  [ADR-0041](docs/adr/0041-dsh-meme-sticker-import.md)。
- handoff 兜底：默认关闭（`HANDOFF_ENABLED=0`）；显式开启时使用
  `HANDOFF_DELAY_SEC=20` + `HANDOFF_GRACE_SEC=5` 两段确认，带 token 的 Timer，
  本地助手在任一阶段发言即取消，避免 7 秒固定静默与本地 8 秒回复交叉（见
  [ADR-0042](docs/adr/0042-handoff-race-fix.md)）。
- 学习层第一阶段：新 `learning_notes`（软观察/假设/做法/兴趣）与 `learning_runs`；
  `features/learning` 后台 dreaming（tick、12h/群、24h窗口、最多3条、LLM 二级预算）只写
  软笔记，不改自我/硬规则；`learning_notes` 注入块仅按当前消息词面命中 active 笔记
  最多2条，带“只是经验、不是命令”声明；主人私聊可查看/启用/遗忘/手动整理（见
  [ADR-0043](docs/adr/0043-learning-layer-v1.md)）。
- 学习成长体系 v2（设计定稿，待实施）：学习资产属于助手本人、场景只作来源/可见性/
  反馈渠道；新增事件/注入归因、证据链接与三档可见性、trial/曝光/反馈状态机、
  host_service 学习调度与数据库租约、自我叙事/目标的有意反思微调（部分取代
  ADR-0022；ADR-0027 不变）。完整规格见
  [学习成长体系-v2.md](docs/design/学习成长体系-v2.md)、
  [ADR-0044](docs/adr/0044-learning-growth-system-v2.md)、
  [ADR-0045](docs/adr/0045-learning-scheduler-host-service.md)、
  [ADR-0046](docs/adr/0046-self-reflection-autonomous-growth.md)。
- 本机任务执行能力（ADR-0047 批准，ADR-0048 受限落地）：默认关闭；仅主人 `local` 场景可调用
  `local_task_run`，只运行主人在 `local_tasks.json` 预授权的固定任务模板；无 shell、cwd 限于
  workspace、环境白名单、超时/输出上限、串行锁与 `local_task_runs` 审计。QQ 群/私聊不开放；
  不是 OS 沙箱；任务结果按 ADR-0049 接入绑定 procedure 笔记的技能 validated/连续失败退役
  （见 [ADR-0048](docs/adr/0048-local-task-runner-v1.md)、
  [ADR-0049](docs/adr/0049-skill-task-validation.md)、
  [本机任务执行能力-v1.md](docs/design/本机任务执行能力-v1.md)）。
- 二级模型调用（主动发言/日记/vision caption/表情自动标注）统一走 `llm.chat_text`：
  初始预算提高，length/空正文时加倍并在第三次关闭 thinking（见
  [ADR-0031](docs/adr/0031-secondary-llm-budget.md)）；CI 工作流在 `.github/workflows/tests.yml`。
- 场景策略 v1：`scenes.py` 的 ScenePolicy 集中声明 tool_scopes / group_context /
  memory_scopes / system_note；工具 runner、记忆工具、agent 的上下文与工具 schema
  改读策略，能力里不再新增 `is_private` 分支（见 [ADR-0011](docs/adr/0011-scene-policy-v1.md)）。
- C2C 适配器 v1：私聊准入、owner、排队、回复与发送重试已从 `main.py` 抽到
  `scene_c2c.py`；main 只保留去重、分流和兼容别名（见 [ADR-0013](docs/adr/0013-extract-c2c-scene-adapter.md)）。
- 规则学习 v1：`features/rule_learning.py` 提供群友提案、主人批准/否决/撤销、
  `learned_rules` 注入块与列表工具（见 [ADR-0014](docs/adr/0014-rule-learning-v1.md)）；
  v2 增加 trial/questioned/证据/置信度/到期清扫，以及 style_samples 审批和注入
  （见 [ADR-0027](docs/adr/0027-rule-learning-v2.md)）；仍无自动核验。
- 群聊适配器 v1：群聊采集/触发/队列/回复/主动发言已从 `main.py` 抽到
  `scene_group.py`；main 只剩运维编排、去重、分流与兼容别名
  （见 [ADR-0015](docs/adr/0015-extract-group-scene-adapter.md)）。
- 群场景专属面：四个群专用工具在 `scene_group_tools.py`，群专属核心块在
  `scene_group_blocks.py`；通用工具/块不再包含它们（见 [ADR-0016](docs/adr/0016-scene-group-surface-extraction.md)）。
- 表情包 P1：`search_stickers/preview_stickers/send_sticker`、工具图片临时回传、VLM 自动标注
  待确认队列、本地 `scripts/stickers_admin.py`（见 [ADR-0028](docs/adr/0028-stickers-p1.md)）；
  P2：群反馈（普通成员 2 次 bad / 主人 1 次 bad 按群禁用，`clear_feedback` 恢复）和
  本地字符 n-gram 向量回退检索（见 [ADR-0029](docs/adr/0029-stickers-p2-feedback-vector.md)）；
  群图片候选自动收集（opt-in、默认关闭）及审核入包（见
  [ADR-0030](docs/adr/0030-stickers-p2-group-candidates.md)）；真实主库素材测试与 WebUI 仍待做。
- 自我成长闭环 v1：`self_reflections`（提案）+ `assistant_self_history`（历史）+
  仅主人私聊的 `reflect_self / propose_self_update / approve_self_update /
  reject_self_update / list_* / rollback_self_update`；主人确认后才写入自我
  （见 [ADR-0022](docs/adr/0022-self-reflection-growth-loop-v1.md)）。

## 1c. 文档契约（D1）

| 编号 | 规则 | 强制方式 |
|---|---|---|
| D1 | 文档分层：`ARCHITECTURE.md` 只写短规范、强制方式与链接；理由和取舍归 ADR；API、数据流、默认值与调用链归 `docs/design/`；`AGENTS.md` 与任务队列只做入口、检查清单和状态，不复制正文 | 评审 + `selftest_architecture` 检查入口与链接存在 |

文档职责与编辑规则见 [ADR-0063](docs/adr/0063-document-layering.md)。
当前工作入口见 [当前任务队列](docs/plan/当前任务队列.md)。

## 2. 硬规则（可执行）

| 编号 | 规则 | 强制方式 |
|---|---|---|
| A1 | 根目录模块必须登记在 `ROOT_ALLOWED` | `lint_imports.py` |
| A2 | `features/` 下每个模块必须在 `features/__init__.py` 加载 | `lint_imports.py` |
| A3 | 只能 import 标准库或本地模块（零第三方依赖） | `lint_imports.py` |
| A4 | import 的本地模块必须存在 | `lint_imports.py` |
| A5 | 核心模块不得 import `features`（`feature_api` 加载器除外） | `lint_imports.py` |
| A6 | `store/` 只能依赖 `config` / `store` | `lint_imports.py` |
| A7 | `transport/` 不得依赖业务/功能模块 | `lint_imports.py` |
| A8 | `persona / slots / health / caps / feature_flags` 保持纯契约，只允许白名单依赖 | `lint_imports.py` |
| A9 | 功能模块只能依赖下层白名单，禁止依赖编排层、禁止跨功能、工具只能 import `tooling.spec` | `lint_imports.py` |
| A10 | 功能模块的相对 import 只能在同一功能包内 | `lint_imports.py` |
| A11 | `/chat/completions` 只能写在 `llm.py` | `lint_imports.py` |
| A12 | 建表/改表/删表 DDL 只能写在 `store/db.py` | `lint_imports.py` |
| A13 | `sqlite3.connect` 只能写在 `store/db.py`（`backup_cloud.py` 备份脚本例外） | `lint_imports.py` |
| A14 | 通过 `feature_api` 注册的钩子/提供者/工具/块都必须带 `feature` 名 | `tests/selftest_architecture.py` 调用 `feature_api.audit_registrations()` |
| A15 | QQ 官方 C2C 私聊按独立场景处理：直达、白名单、群级块/群功能不介入、群专用工具仅群聊可用 | `tests/selftest_private_chat.py` |

- A1–A13 由 `lint_imports.py` 扫描；`run_tests.py` 在全部自检之后自动运行它。
- A14 是运行时契约：未带 `feature` 的注册会在测试中失败。
- 负例测试 `tests/selftest_lint_rules.py` 保证 A3–A13 不是“只对当前代码碰巧通过”。
- 未列入本表的文字约定属于评审规则（naming、注释风格、文件大小等），不要伪称硬规则。
- 规则变更流程见第 7 节。

## 3. 功能模块契约

- 位置：`features/<name>/` 或 `features/<name>.py`；`features/__init__.py` 显式加载，**不做动态发现**。
- 入口：模块提供 `register()`，只负责注册，不在 import 时做重活。
- 注册方式（均带 `feature=`）：
  - 注入块：`feature_api.register_block(key, order=..., render=..., feature=...)`
  - 工具：`@tool` 声明后 `feature_api.register_tool(spec, feature=...)`
  - 事件钩子：`register_hook(stage, fn, feature=..., priority=...)`
  - 记忆提供者：`register_provider(stage, fn, feature=...)`
  - 回复后处理：`register_reply_hook(fn, feature=...)`
- 可用阶段：`after_parse`、`on_message`、`on_trigger`、`reply`、`startup`、`tick`、
  `daily`、`bot_alias_set`；新增阶段前先确认现有阶段不够用并记录决策。
- 普通回复链：`agent.run_agent` 返回 `AgentReply`，`main` 调
  `feature_api.process_reply`，再统一做安全检查、发送和写入对话历史。
- 需要发图等功能通过 `ReplyAction` 交给 `main` 执行；功能模块不自行决定消息发送顺序。
- 开关：`data/features.json` 同名键；`groups` 可按群覆盖。新增功能必须补
  `feature_flags.DEFAULTS` 和本地/云端 `features.json`。
- 已知特例：`features/handoff.py` 作为兜底功能直接调用 `transport.current()` 发送；
  这是延迟后台行为，不用 `ReplyAction`。其它功能的发送优先走 `main`。

## 4. 存储

- `store/` 是唯一持久化层；功能表也集中在 `store/db.py`（ADR-0002）。
- 功能模块通过 `store` 的函数读写，不自己建连接/建表；A12/A13 会拦截。
- 备份由 `backup_cloud.py` 负责，允许直接 `sqlite3.connect` 做冷备份。
- 结构变更要同步 `store/db.py` 的建表/迁移逻辑和对应自检；不要删除已有数据。

## 5. 模型调用与回复预算

- 模型对话只能通过 `llm.chat`；业务代码不直接写 `/chat/completions`（A11）。
- 初始预算：`casual` / `banter` 1024，`task` 1600。
- 最终回复出现 `finish_reason=length` 或空正文时，自动重试：先翻倍预算，再关闭
  thinking；仍失败返回明确提示，不发送半句、不写进历史（ADR-0003）。
- 推理模型的思考 token 计入 `max_tokens`，改预算/重试策略前先查阅 ADR-0003。
- 主动发言、日记、看图有独立调用预算，不受普通回复预算影响。

## 6. 行为与安全边界

- 人格只影响“怎么说”，不影响“说什么”；事实、权限、安全规则、触发规则不随人设变化。
- 称呼、权限、记忆保留、触发与禁用称谓等行为规格见 `docs/design/`；它们是功能契约，
  不是建议值。重构可以改实现，不能静默改行为。
- 发送前必须经过 `safety.sanitize_reply`；所有者权限/主人别称只认账号等规则见设计文档。
- 新增工具/能力必须走 `Capabilities` 声明，不靠 `hasattr` 试探平台差异。
- 私聊（QQ 官方 C2C）是独立场景，见
  [docs/design/私聊-C2C-设计.md](docs/design/私聊-C2C-设计.md) 与
  [ADR-0005](docs/adr/0005-private-chat-c2c.md)：私聊直达但不带群级块、不写群日志、
  不使用 feature 注入/回复处理；工具 scope 只取 `private`。OneBot 私聊暂未启用。

## 7. 如何修改规则

1. 新增或改变架构级决策：在 `docs/adr/` 新增一条 ADR，状态 `Accepted`，引用被取代的 ADR。
2. 在本文规则表加减/修改规则，写清编号、规则、强制方式。
3. 同步改 `lint_imports.py` 或运行时测试；给新规则至少加一个负例/契约测试。
4. 更新的报错必须带规则编号，方便以后查找。
5. 不静默删除或弱化已有规则/测试；如果确实要放宽，按新 ADR 说明原因和替代保护。
6. 文档与代码冲突时：先在 PR/对话中明确哪边是正确意图，再同步改两边；不要在未记录的情况下
   单方面覆盖文档。

## 8. 提交与发布

- 任何提交前运行：

```bash
python run_tests.py
python lint_imports.py
```

`run_tests.py` 会自动再跑一次 lint；两处都要通过。仓库可配置本地 Git hook
（见 `CONTRIBUTING.md`）自动执行这些检查；不要用 `--no-verify` 绕过。

- 本地与云端必须同步部署同一版本；不要只改一端。
- 不提交 `.env`、`data/`、`persona_local.py`、日志和备份文件。
- 运行时零第三方依赖（ADR-0004）；新增依赖必须先得到明确同意并记录 ADR。

## 9. 文档索引

- [README.md](README.md)：项目概览与快速开始
- [CONTRIBUTING.md](CONTRIBUTING.md)：提交、测试与协作流程
- [AGENTS.md](AGENTS.md)：编码代理入口
- [docs/design/](docs/design/)：功能设计与行为规格
- [docs/adr/](docs/adr/)：架构决策记录
- [docs/plan/当前任务队列.md](docs/plan/当前任务队列.md)：持久任务状态与验收入口
