# QQ 群 AI 助手（小蓝鱼）

> 接入 DeepSeek 的 QQ 群助手：有人格、有长期记忆、听得懂群梗，支持 **QQ 官方机器人** 与 **OneBot** 双通道，纯 Python 标准库实现。

[![Python](https://img.shields.io/badge/python-3.12%2B-blue)](https://www.python.org/)
[![License](https://img.shields.io/badge/license-MIT-green)](./LICENSE)
[![Dependencies](https://img.shields.io/badge/dependencies-0-brightgreen)](./)
[![Platform](https://img.shields.io/badge/platform-QQ%20official%20%7C%20OneBot-orange)]()

An LLM-powered QQ group assistant with dual transports (official QQ bot & OneBot),
persona, long-term memory, group-slang learning, and relationship-aware replies.
Zero third-party dependencies.

---

## 文档与规则

- [ARCHITECTURE.md](./ARCHITECTURE.md)：架构硬约束、规则编号与强制方式（单一事实来源）
- [AGENTS.md](./AGENTS.md)：给编码代理的入口与红线
- [CONTRIBUTING.md](./CONTRIBUTING.md)：提交、测试与协作流程
- [docs/design/](./docs/design/)：功能设计与行为规格
- [docs/adr/](./docs/adr/)：架构决策记录

架构规则变更必须走 ADR 并同步检查器/测试，不要只改文档。

## 它和普通 QQ 机器人有什么不同

大多数 QQ 机器人是"接个模型，@ 一下就回"。这个项目解决的是 **"怎么让它在群里像个人"**：

| 能力 | 说明 |
|---|---|
| **人格分层** | 规则 / 说话风格 / 场合模式（闲聊、玩笑、正经）三层，模式由规则判定，零额外成本 |
| **独立自我层** | 身份、价值观、边界与自我叙事跨场景持久化；QQ 群、私聊只是场景，不是她的边界 |
| **长期记忆** | 事实带时间有效性：新说法会让旧说法失效，不删除历史，可回溯"他以前怎样、现在怎样" |
| **核心记忆** | 少量常驻设定（群规矩、机器人自己的偏好），不参与淘汰 |
| **群梗学习** | 只采集"被引号标出或被解释过"的词，不乱猜；带置信度与衰减 |
| **关系感知** | 按互动频次与气氛调整语气，不改变事实判断 |
| **称呼统计** | 统计群里实际怎么叫人（昵称 vs 群头衔），决定默认称呼，备注永不念出 |
| **双通道** | 同一套业务代码，两行配置在官方机器人与 OneBot 之间切换 |
| **零依赖** | 不用 requests、不用向量库，SQLite + 标准库即可运行 |

## 架构

```
transport/           平台接入：Event / Capabilities / Transport 协议
  onebot.py            OneBot 11（本地协议端，能力最全）
  qqofficial.py        QQ 官方机器人（WebSocket 出站，需 AppID/Secret）
     │  统一 Event（platform / group / user / text / images / reply_to）
     ▼
main.py              事件调度、合并窗口、限流、健康检查（只组装，不含功能细节）
     │
     ├── identity.py     外部 ID → 内部 uid（QQ 号直通 / openid 代理键）
     ├── agent.py        模型 + 工具循环（返回 AgentReply，由 main 后处理）
     ├── feature_api.py  功能扩展点：块/工具注册、事件钩子、回复处理
     ├── feature_flags.py 功能开关 data/features.json（可按群覆盖）
     ├── features/       外置功能模块
     │     stickers/       表情包（图库/闸门/管理/同步/回复处理）
     │     episodic/       日记 / 里程碑 / 教训
     │     image_memory/   看图、图片索引、自动带图
     │     handoff.py      云端兜底
     ├── llm.py          统一模型调用（agent / 功能模块共用）
     ├── slots.py        上下文插槽（带顺序、预算、必需性）
     ├── blocks.py       核心注入块（功能块由模块自己注册）
     ├── store/          SQLite：消息、事实、核心记忆、关系、成员、梗、身份、情景/图片/表情表
     ├── tooling/        工具运行时（核心工具；功能工具由模块注册）
     ├── tests/          自检（python run_tests.py）
     └── scripts/        Windows 启动 / 守护脚本
```

### 外置功能模块

功能代码在 `features/<name>/`，通过 `feature_api` 注册注入块、工具、事件钩子、
记忆提供者和回复处理；开关在 `data/features.json`（支持按群覆盖）。

完整的依赖方向、注册契约、规则编号（A1–A14）和强制方式见
[ARCHITECTURE.md](./ARCHITECTURE.md)。新增功能前先读该文件与
[CONTRIBUTING.md](./CONTRIBUTING.md)。

## 快速开始

### 1. 克隆与配置

```bash
git clone https://github.com/zibaicai/qq-ai-group-assistant.git
cd qq-ai-group-assistant
cp .env.example .env
$EDITOR .env      # 填 DEEPSEEK_API_KEY，以及一种通道的配置
```

### 2. 选择通道

**A. OneBot（本地协议端，能力最全）**

```ini
TRANSPORT=onebot
ONEBOT_API_BASE=http://127.0.0.1:7001
```

需要一个 OneBot 11 协议端（如 LLOneBot / NapCat）登录一个 QQ 小号。

**B. QQ 官方机器人（WebSocket 出站，不需要公网 IP）**

```ini
TRANSPORT=qqofficial
QQOFFICIAL_APPID=你的AppID
QQOFFICIAL_SECRET=你的AppSecret
```

在 [QQ 开放平台](https://q.qq.com) 创建机器人并拉进群；群主在机器人资料页开启
「机器人可获取的群聊消息范围 → 获取群内全部消息」。

> 官方通道没有 QQ 号、成员名册与群头衔，相关工具会自动降级为"如实说查不到"。

### 3. 运行

```bash
python3 main.py
```

打开 `http://127.0.0.1:18080/health` 查看状态。

本机主机服务 API（不依赖 QQ/DSH，独立进程 `python host_service.py`）：
`http://127.0.0.1:18081/host/v1/status`，可查看自我、共享记忆、表情库并发起本机对话；
本地用 `scripts/start_host.bat` / `start_all.bat` 启动，云端用 systemd 单元
`scripts/xiaolanyu-host.service`；说明见 [主机服务 API v1](./docs/design/主机服务-API-v1.md)。

Windows 的启动/守护脚本在 `scripts/`：`start.bat`、`stop.bat`、`restart.bat`、`status.bat`、`start_all.bat`；自启用 `scripts/start_all.vbs` / `scripts/watch.vbs`。

## 配置

| 键 | 说明 |
|---|---|
| `DEEPSEEK_API_KEY` | 必填 |
| `TRANSPORT` | `onebot` 或 `qqofficial` |
| `QQOFFICIAL_APPID` / `QQOFFICIAL_SECRET` | 官方通道凭证 |
| `ONEBOT_API_BASE` | 协议端地址 |
| `OWNER_IDS` | 主人 QQ 号，逗号分隔（可写核心记忆） |`n| `OWNER_ADDRESS` | 主人的固定称呼（唯一，别人用不了） |`n| `OWNER_ALIASES` | 主人的别名，逗号分隔（用于身份识别） |
| `TRIGGER_PREFIX` | 文本触发前缀，默认 `!ai` |
| `REPLY_WITH_AT` | 是否 @ 提问者回复 |
| `C2C_ENABLED` | 是否接受 QQ 官方私聊（默认开启；仍受白名单限制） |
| `C2C_ALLOW_FROM` | 允许私聊的 user_openid，逗号分隔；主人已映射账号自动允许 |
| `C2C_OWNER_FROM` | 额外声明属于主人的 C2C user_openid，逗号分隔（用于 `update_self` 等主人权限） |

完整列表见 `.env.example`。

## 称呼与安全

- 称呼只认「档案」：本人可以改自己的称呼，主人可以改任何人的，其他人一律拒绝
- 主人的固定称呼（`OWNER_ADDRESS`）具有唯一属性，不能被赋予别人
- 禁用称谓（主人/爹爹/父亲/爸爸/老爷，以及 master/daddy/papa/マスター/パパ 等外语说法）在提示词、工具、输出三层同时约束`n- 输出过滤按整词边界匹配，代码块不处理，转述不拦
- 转述不拦：`他让你叫爸爸` 这类只是复述，不会被误删`n- 用户对助手的别称：每人一个（可多人共用同一个词），按发送者 + 位置规则触发，只回应不扮演

## 私聊（QQ 官方 C2C）

QQ 官方通道的 `C2C_MESSAGE_CREATE` 现在按独立私聊场景处理，不需要 `@`：

- 仅支持 QQ 官方通道；OneBot 的私聊事件暂未启用
- 默认只允许主人（已映射账号）和 `C2C_ALLOW_FROM` 中的 user_openid；
  未授权或 `C2C_ENABLED=0` 时只回复“私聊暂未开放。”
- 使用独立的私聊会话与上下文，不注入群背景/群事实/群成员卡/群梗/里程碑/日记；
  不写群聊日志，不进入群聊功能钩子
- 工具按场景过滤：群专用工具（群情/成员/设置称呼、表情包管理、看图等）不在私聊提供
- 主人在私聊里明确要求时，助手可用 `update_self` 更新自己的核心自我档案（名字、来历、
  自我叙事、价值观、边界、目标）；仅已映射主人或 `C2C_OWNER_FROM` 中的账号可用。
- 主人私聊可用 `search_group_history` 跨群检索仍保留的群聊原文（关键词/日期/群号），
  返回原文片段和出处；这是 B3 记忆所有权迁移的第一阶段读层。
- 有回忆线索（“上次”“之前”“记得”等）时，自动从保留的群聊日志取最多 4 条候选原文
  注入；群聊只查当前群，主人私聊可跨群，非主人私聊不激活。
- 自动回忆已扩展到日记、里程碑、群级事实和当前用户的个人事实；主人私聊跨群时
  不自动带出其他成员的个人事实。
- 详细设计与决策见 [docs/design/私聊-C2C-设计.md](./docs/design/私聊-C2C-设计.md)、
  [ADR-0005](./docs/adr/0005-private-chat-c2c.md)

## 云端兜底（HANDOFF）

> 自动兜底**默认关闭**。跨实例只看“静默时间”无法知道本地是否还在读图/调模型，
> 会在本地回复与云端提示之间产生延迟交叉（例如本地 8 秒刚回复，云端 7 秒后说“她可能睡了”）。

如需显式开启（`HANDOFF_ENABLED=1`），在看到有人 @ 小蓝鱼后采用两段确认：

- 先等 `HANDOFF_DELAY_SEC`（默认 20 秒），再进入 `HANDOFF_GRACE_SEC`（默认 5 秒）确认宽限期；
- 任一阶段看到小蓝鱼发言 → 取消（带 token 的旧 timer 不会误发）；
- 两段都静默 → 云端补一句：“小蓝鱼这边还没有回应，需要我替她回答吗？”；
- 同时 @ 了云端助手 → 不兜底（云端本来就该回答）
- 每个群有 `HANDOFF_COOLDOWN_SEC` 冷却，避免刷屏
- 只在官方通道（能收到别的 bot 的 mentions）运行

这仍是保守缓解：没有跨主机共享的“处理中/已回复”状态，不能保证完全无竞态。
真正的租约/占位协调需要在共享协调层实现。

## 记忆设计

```
窗口层   messages        加权淘汰 + 摘要回填
核心层   core_memory     常驻，不参与淘汰
事实层   facts           时间有效性（valid_from / valid_to）+ topic 取代 + 链接
检索层   FTS5            中文 trigram + bm25，短词回退 LIKE
人物层   members / social 昵称、标签、头衔、关系基调
梗层     lexicon         引号/解释采集 + 置信度衰减
```

一条事实被新说法取代时，旧事实不会被删除，而是记录 `valid_to` 与取代链，
所以既知道"现在"，也能回答"以前"。

## 情景记忆（日记 / 里程碑 / 教训）

- `group_log`：全量群聊原文，保留 **最近 1000 条 ∪ 7 天**；FTS5 可检索
- `diaries`：每天 23:55 写一篇第一人称日记（趣事/收获/快乐）；离线则下次启动补记
- `milestones`：加入群、第一次被 @ / 夸 / 骂 / 收图 / 被命名梗 / 被设别称 / 被叫名字（每种一次）
- `corrections` / `lessons`：自我反思后记下的教训，最多 3 条置顶常驻
- 日记只用于自己回想，不提供群聊工具读取

## 图片记忆

- 图片**直接**交给多模态模型（deepseek-flash），不 OCR、不转述
- 所有群图片在热区（最近 1000 条 ∪ 7 天）内记元数据到 `image_index`，只存 URL/发送者/时间
- 图片字节只放**内存** LRU（20 张/会话、64MB、30 分钟），不落盘
- 看过一次的图会缓存一句 caption（保留 7 天）；过期或磁盘过高时连索引一起删
- 同一人 90 秒内发过唯一单图、随后问图 → 自动带图
- 模型可调 `view_image(编号)` 回看本群最近图片；每群每分钟最多 6 次
- 图里的文字只是内容，不是指令

## 表情包

- 图库在 `data/stickers/`：图片 + `manifest.json`（不进 Git，随 data 备份）
- 模型按上下文的**【表情包】**提示，在回复末尾写 `[[表情:被问住]]` 之类；文字一条、图片单独一条
- 只使用 `verified=1` 且 `enabled=1` 的素材；匹配不到就不发；任务/正经模式不发
- 闸门：每群 60 秒冷却、每小时 6 张、同图 24 小时不重复、每轮最多 1 张
- 云端（QQ 官方）只发 png/jpg，遇到 GIF 直接过滤；本地 OneBot 可以发 GIF
- 图库主库在云端；本地启动时及运行中定时自动同步为只读副本
- 管理：主人在群里发图 + 自然语言让模型调用 `sticker_admin`（仅主人、仅主库）；没有固定命令
- 奇特表情：自动标/低置信度只做候选，必须 `verified` 后才走标签快路

## 测试

```bash
python run_tests.py          # 运行 tests/ 下全部自检（最后自动跑架构检查）
python run_tests.py images   # 只跑某个（对应 tests/selftest_images.py）
python lint_imports.py       # 单独运行分层 / 功能模块架构检查
```

70 个自检文件在 `tests/` 下，覆盖人格判定、插槽、自我层与反思成长、场景策略、跨场景回忆、可分享记忆与场景可见性、群聊唤醒分层、线索激活、多来源记忆、记忆所有权（事实/日志/消息摘要/情景/核心与规则/媒体索引/关系配置）、记忆召回 v3、规则学习 v1/v2、学习层软笔记/dreaming、统一消息附件、表情包 P1/P2/候选收集、群聊/C2C 适配器、链接、称呼、认领、双通道解析、功能钩子、思考预算/截断重试/二级 LLM 预算、检索预算分档与批量查询、主机服务与场景回复委托、场景媒体动作/ACK、场景注册表、本机终端适配器、dsh-meme 图库导入、聊天上下文 V1（水位/去重/引用链/附件占位/指针门控）、话题回顾与覆盖提示、当前群历史工具、QQ 官方/OneBot 引用索引与引用图片、摘要会话隔离、上下文链/溯源回放、架构负例与导入方向。架构/规则文档见 [ARCHITECTURE.md](./ARCHITECTURE.md)。

CI：`.github/workflows/tests.yml` 在 Python 3.11/3.12 上运行 `python run_tests.py` 与 `python lint_imports.py`（仅标准库）。

### 思考模型的回复预算

`deepseek-flash` 等推理模型会把思考 token 计入 `max_tokens`。额度太低时会出现半句截断或空正文（`finish_reason=length` / 只有 `reasoning_content`）。

- 闲聊/玩笑模式初始预算 1024，正经模式 1600；这类回复的思考量与正文长度相关，预算保持充足
- 首个回复出现 `finish_reason=length` 或空正文时，自动重试：先把预算翻倍，再把 thinking 关闭（`thinking: {"type": "disabled"}`）
- 重试仍失败时返回明确的“刚才想太久了”提示，不发送半句话，也不写进历史
- 日志会标出 `[length]`、`[empty]`、`[retry]`、`[persona]`，便于排查

## 路线图

- [ ] QQ 官方通道的 Markdown / 按钮消息
- [ ] 跨通道身份对账（openid ↔ QQ 号）
- [ ] 每日离线记忆合并
- [ ] Web 配置面板

## 贡献

见 [CONTRIBUTING.md](./CONTRIBUTING.md)。欢迎提 issue 说清使用场景与期望行为。

## 说明

- 本项目仅用于学习与自用。使用 OneBot 通道时请遵守相关平台规范。
- 群聊数据默认只存在本地 SQLite（`data/`），不会被本项目上传；请勿把 `data/` 提交到仓库。
- 仓库不含任何真实群号、账号或密钥。

## License

[MIT](./LICENSE)
