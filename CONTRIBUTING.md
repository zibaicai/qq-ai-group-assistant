# 贡献指南

## 提交前

```bash
for t in selftest*.py; do python3 "$t" || echo "FAIL $t"; done
python3 lint_imports.py
```

两者都要通过。

## 分层约定

```
L0 平台（transport/）
L1 领域（store/、persona、slots）
L2 服务（roster、social、search、media）
L3 编排（agent、blocks、tooling）
L4 传输（onebot、main）
```

- 上层可以依赖下层，**反向依赖会被 `lint_imports.py` 拦下**
- `transport/` 不允许 import 业务模块
- `store/` 不允许 import 上层模块

## 几个约定

1. 人格只影响"怎么说"，不影响"说什么"；事实、权限、安全规则不随人设变化。
2. 新增注入块请注册到 `slots`，带 order / budget / required。
3. 新增工具请在 `tooling/tools/` 里用 `@tool` 声明，写清参数与用途。
4. 涉及平台差异的，走 `Capabilities` 声明，不要 `hasattr` 试探。
5. 不提交 `.env`、`data/`、`persona_local.py`。

## Issue

请说明：使用哪种通道、期望行为、实际行为，以及相关日志片段（注意脱敏）。
