# 贡献指南

## 提交前

```bash
python run_tests.py
python lint_imports.py
```

`run_tests.py` 会在全部自检之后自动再跑一次 `lint_imports.py`；两者都要通过。

本地门禁是可选的，但建议启用：

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install_git_hooks.ps1
```

或直接运行 `scripts\install_git_hooks.bat`。启用后：

- `pre-commit`：`python lint_imports.py`
- `pre-push`：`python run_tests.py`

紧急情况可设置 `QQ_SKIP_HOOKS=1` 或使用 `--no-verify` 临时跳过（不推荐）。

## 先读这些

- [ARCHITECTURE.md](ARCHITECTURE.md)：架构硬约束、规则编号（A1–A14）、强制方式
- [AGENTS.md](AGENTS.md)：编码代理入口与红线
- [docs/design/](docs/design/)：功能设计与行为规格
- [docs/adr/](docs/adr/)：架构决策记录

规则只认一份：架构硬规则以 `ARCHITECTURE.md` 为准，README 和本文件不重复正文。

## 修改架构规则

1. 架构级决策/放宽先新增一条 ADR（复制 `docs/adr/template.md`，只追加、不改旧 ADR）。
2. 同步更新 `ARCHITECTURE.md` 规则表和 `lint_imports.py`（或对应的运行时测试）。
3. 给新规则加至少一个负例或契约测试；报错带规则编号。
4. 不静默删除或弱化已有规则、检查器或测试；若必须放宽，按新 ADR 说明原因。
5. 文档与实现不一致时，先在 issue/PR 中说明哪边是意图，再同步改两边。

## 新增一个外置功能模块

先过 ADR-0006 的主体边界：这是她的**能力**（跨场景可复用，不依赖 QQ/群/私聊），
还是某个**场景适配**（触发、权限、格式、群专用信息）？能力不得按场景写分支或
import 场景适配器；场景只组合能力。不要扩大 `group_id` 主导、C2C 合成群、
`is_private` 分叉等旧债务。

完整契约见 `ARCHITECTURE.md` 第 3 节；最小步骤：

1. 在 `features/` 下建包（例如 `features/foo/`），实现 `register()`；在
   `features/__init__.py` 显式加载。
2. 用 `feature_api` 注册块/工具/钩子/提供者；全部带 `feature="foo"`。
3. 在 `feature_flags.DEFAULTS` 增加开关默认值；补齐本地/云端
   `data/features.json`。
4. 只依赖下层；不要在功能模块里 import `agent/blocks/main/tooling`（`tooling.spec`
   除外），不要自己连接数据库或写 DDL。
5. 写自检并运行 `python run_tests.py`；新增架构级边界时同步更新 docs/ADR。
6. 需要与平台相关的能力时走 `Capabilities`；发图等普通附加动作走 `ReplyAction`。

## 几个约定

1. 人格只影响“怎么说”，不影响“说什么”；事实、权限、安全规则和触发规则不随人设变化。
2. 称呼、权限、记忆保留、触发与禁用称谓等行为规格见 `docs/design/`；重构可以改实现，不能静默改行为。
3. 涉及平台差异的，走 `Capabilities` 声明，不要 `hasattr` 试探。
4. 不提交 `.env`、`data/`、`persona_local.py`、日志、备份文件。
5. 本地与云端保持同一版本；部署前先确认测试通过。

## Issue

请说明：使用哪种通道、期望行为、实际行为，以及相关日志片段（注意脱敏）。
