# 贡献指南

## 提交前

```bash
python run_tests.py
python lint_imports.py
```

`run_tests.py` 最后会自动再跑一次 `lint_imports.py`；两者都要通过。

## 分层约定

```
L0 平台      transport/、onebot、wsclient、netx、config、caps、health
L1 领域      store/、persona、slots、feature_flags、llm
L2 服务      roster、social、search、media、alerts、identity、proactive
L3 编排      agent、blocks、tooling、feature_api
L4 组成      main、sync、scripts
外置功能     features/<name>/（只能依赖 L0-L2、feature_api、feature_flags、slots、
             persona、tooling.spec）
```

- 上层可以依赖下层，**反向依赖会被 `lint_imports.py` 拦下**
- `store/` 不得 import 上层（只允许 `config`、`store`）
- `transport/` 不得 import 业务/功能模块
- **核心不得 import 任何具体功能模块**（只有 `feature_api` 负责加载）
- **功能模块不得 import `agent`、`blocks`、`main`、`tooling`（`tooling.spec` 除外）、`onebot`**
- 根目录每个 `.py` 都要登记在 `lint_imports.py` 的 `ROOT_ALLOWED`；`features/` 下每个模块都要在 `features/__init__.py` 登记
- 所有 import 必须是标准库或本地模块（零第三方依赖）
- 新增开关：`features.json` 同名键；功能代码里由 `feature_api` 自动按开关与群覆盖过滤

## 新增一个外置功能模块

1. 在 `features/` 下建包（例如 `features/foo/`），实现 `register()`；在 `features/__init__.py` 里登记加载。
2. 需要注入块就用 `feature_api.register_block(key, order=..., render=..., feature="foo")`；
   需要工具就用 `@tool` 声明并通过 `feature_api.register_tool(spec, feature="foo")` 注册；
   需要事件/定时就用 `register_hook(stage, fn, feature="foo", priority=...)`。
3. 在 `feature_flags.DEFAULTS` 里加默认值，并写进 `data/features.json` 文档/示例。
4. **只能 import 下层**；不要从核心 `agent/blocks/main` 拿东西；需要模型调用用 `llm.chat`。
5. 为它写自检（`tests/selftest_*.py`），确认 `python run_tests.py` 和 `lint_imports.py` 都过。

## 几个约定

1. 人格只影响"怎么说"，不影响"说什么"；事实、权限、安全规则不随人设变化。
2. 新增注入块请注册到 `slots`，带 order / budget / required；功能块由 `feature_api` 注册。
3. 新增工具请在 `tooling/tools/` 或功能模块里用 `@tool` 声明，写清参数与用途。
4. 涉及平台差异的，走 `Capabilities` 声明，不要 `hasattr` 试探；发图等特殊能力用 `Transport.send_image`。
5. 不提交 `.env`、`data/`、`persona_local.py`。

## Issue

请说明：使用哪种通道、期望行为、实际行为，以及相关日志片段（注意脱敏）。
