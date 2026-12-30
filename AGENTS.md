# 给编码代理的约定（AGENTS.md）

本仓库是持续存在的 AI 助手「小蓝鱼」。QQ 群、私聊、CLI 等都只是她的场景/接口。
开始改动前先读：

1. [ARCHITECTURE.md](ARCHITECTURE.md)：架构硬规则（带编号与强制方式）
2. [CONTRIBUTING.md](CONTRIBUTING.md)：提交、测试、协作流程
3. [当前任务队列](docs/plan/当前任务队列.md)：当前范围、状态与验收入口
4. 相关功能设计：[docs/design/](docs/design/)
5. 相关架构决策：[docs/adr/](docs/adr/)

## 主体边界（每次新增工具/能力前必查，ADR-0006）

- 先分类：这是**她的能力/自我**，还是**某个场景的适配**？群消失后它还属于她吗？
- **能力（工具/技能）不依赖场景**：不得 import QQ/OneBot/transport/roster 等场景专用
  模块，不得按 `group_id`、`is_private`、频道类型写业务分支；场景差异用契约字段、
  声明式 scope/策略或场景适配器注入的配置表达。
- **场景只做适配**：QQ 群/C2C/CLI 的触发规则、格式、权限、群专用信息归场景适配器；
  场景组合已有能力，不复制或改写能力实现，不把场景逻辑塞进核心 agent。
- **记忆属于助手**：新记忆以助手为所有者，带场景/时间/人物/可见性标签；场景隔离
  是访问/表达策略，不是按群切分多个“她”。不要再用 `group_id` 当长期记忆的永久所有者主键。
- **核心自我分层慢变**：称呼/身份种子与安全边界由主人/规则层控制；成长字段
  （自我叙事、看重的事、目标、兴趣）可由有意反思或主人私聊中的 `revise_self`
  修订，全部只追加留痕；场景群聊不能自动改写核心自我。
- 现有 `group_id` 主导的记忆、C2C 合成群、`is_private` 分叉、群专用工具是**迁移债务**：
  新增/修改代码不得扩大这些债务；触及旧模块时优先抽出场景适配器。
- 自我核心在 `self_profile.py` + `store/assistant_self.py` +
  `assistant_self_history` 账本；修改它的语义属于 B4 核心自我，不能顺手让场景聊天直接改写。
- 块是否适用于某场景由 `slots.Block.scenes` 声明；不要在新块/新能力里按
  `is_private` 或 `group_id` 写场景分支。
- **场景上下文（B5）**：实现前读[装配规格](docs/design/场景上下文装配.md)与
  [ADR-0062](docs/adr/0062-scene-agnostic-context-assembly.md)，逐项确认：
  - [ ] 触发策略与上下文策略分开，背景走 `scene_context` provider，不在核心按场景写分支
  - [ ] 背景只是本次调用的不可信资料，不自动触发回复、不写历史/摘要、不进 system
  - [ ] 场景隔离、预算、去重、诊断与回归测试齐备
- **功能状态**只记在[当前任务队列](docs/plan/当前任务队列.md)，不在架构硬规则里追加落地日志。

## 动手前

- 用户说“只讨论”时：只分析、查证、给方案，**不要改文件、不要部署**。
- 用户明确说“开始实施”后：按已确认的范围改，不擅自扩大范围。
- 修改核心/功能结构前，先确认相关规则编号与 ADR；有冲突先说明。
- 保留现有行为和人格/安全语义；重构时行为不变，需要行为变更时先征得同意。

## 提交前必须运行

```bash
python run_tests.py
python lint_imports.py
```

`run_tests.py` 会自动跑 lint；两者都要通过。不要用 `--no-verify` 绕过仓库门禁。

## 硬性禁止

- 不引入第三方 Python 依赖（只允许标准库 + SQLite；A3 / ADR-0004）。
- 核心模块不 import `features`；只有 `feature_api.py` 可以加载（A5）。
- 功能模块不 import `agent / blocks / main / tooling` 的其它模块，不跨功能 import（A9/A10）。
- 不在 `store/db.py` 以外写 DDL、开 `sqlite3.connect`（A12/A13；备份脚本例外）。
- 不在 `llm.py` 以外写 `/chat/completions`（A11）。
- 新功能不把逻辑写进 `main / agent / blocks / tooling/tools`；用 `features/` +
  `feature_api` 注册块/工具/钩子/提供者，并带 `feature=`（A14）。
- 新工具/能力不按场景写分支、不依赖场景适配器；场景专属功能放到场景适配器/对应的
  外置功能，再由场景按策略启用（B1–B4）。
- 新功能不在 `features/__init__.py` 登记、不补 `feature_flags.DEFAULTS`、
  不补本地/云端 `features.json` 的，不要提交。
- 不修改已接受的 ADR 正文；改决策要新增 ADR 并更新 [ARCHITECTURE.md](ARCHITECTURE.md)。
- 不提交 `.env`、`data/`、`persona_local.py`、日志、备份文件。
- 不静默扩权、不放宽安全检查、不删除已有数据。

## 新增功能的最小步骤

1. 在 `features/` 建包/模块，实现 `register()`，在 `features/__init__.py` 加载。
2. 按规则注册块/工具/钩子/提供者（全部带 `feature=`）。
3. 在 `feature_flags.DEFAULTS` 增加开关默认值；本地/云端补 `features.json`。
4. 同步阅读并更新相关 `docs/design/` 文档；架构级变化新增 ADR。
5. 增加自检，运行全部测试与 lint。

## 本地/云端与运维

- 本地与云端保持同一版本、同一运行配置；部署前先读 `CONTRIBUTING.md`。
- 不把密钥写进代码或日志；不无授权修改生产环境。
- 变更涉及云端时，部署后检查服务状态与日志；涉及用户可见行为时在回复中说明。
- 本项目约定：讨论阶段不打扰；获得批准后直接实施并同步本地/云端（如适用）。
