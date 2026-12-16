# ADR-0001：外置功能模块与 feature_api

- 状态：Accepted
- 日期：2026-12-16
- 相关规则：[ARCHITECTURE.md A1–A10, A14](../../ARCHITECTURE.md)

## 背景

早期新增功能（表情包、日记、里程碑、图片记忆、兜底等）会直接修改
`agent.py`、`main.py`、`blocks.py`、`tooling/tools/`，功能之间通过直接 import
耦合；视觉/日记模块还反过来 import `agent` 取模型调用能力。新增功能越多，
核心越难读，也越难单独关闭或移除。

## 决策

1. 核心文件保持平铺，不整体搬迁到 `core/`；新功能代码放到 `features/<name>/`。
2. 核心不 import 具体功能模块，只通过 `feature_api.py` 注册/调用。
3. 功能模块通过 `feature_api` 注册：
   - 注入块 `register_block(..., feature=...)`
   - 工具 `register_tool(spec, feature=...)`
   - 事件钩子 `register_hook(stage, fn, feature=...)`
   - 记忆提供者 `register_provider(...)`
   - 回复后处理 `register_reply_hook(...)`
4. 依赖方向：
   - 功能模块只能依赖 L0–L2、`feature_api`、`feature_flags`、`slots`、`persona`、
     `tooling.spec`；不得依赖 `agent`、`blocks`、`main`、`tooling` 其它模块或其他功能模块。
   - 核心不能 import 具体功能模块；只有 `feature_api` 负责加载。
5. `feature_api` 按 `feature_flags` 实时开关（可按群覆盖）注册、派发。
6. 不引入动态插件发现/市场机制；`features/__init__.py` 显式列出要加载的功能。
7. 普通回复由 `main` 统一发送和写历史；功能模块通过回复钩子返回文本与
   `ReplyAction`，不直接控制发送流程。

## 后果

- 新增功能只需在 `features/` 建模块并登记，不必改核心；核心对功能保持无感知。
- `lint_imports.py` 的 A1–A10 与 `tests/selftest_architecture.py` 的 A14 契约检查
  把上述方向固化为可执行门禁。
- `feature_flags` 与根目录登记需要人工维护；新增功能时必须同步更新
  `ROOT_ALLOWED`、`features/__init__.py`、`feature_flags.DEFAULTS` 和自检。
- 旧的 `persona / social / member_card / lexicon / proactive` 开关仍由核心块处理，
  不在本次迁移范围；新增功能不得沿用这种写法。
