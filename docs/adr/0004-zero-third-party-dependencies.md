# ADR-0004：零第三方依赖

- 状态：Accepted
- 日期：2026-12-16
- 相关规则：[ARCHITECTURE.md A3](../../ARCHITECTURE.md)

## 背景

项目需要同时跑在本地 Windows 和云端 Ubuntu，部署尽量简单，避免虚拟环境漂移、
依赖安装失败和供应链风险。现有实现全部使用标准库和 SQLite。

## 决策

1. 运行时代码只允许 Python 标准库和本地模块，不引入 pip 第三方包。
2. HTTP 访问使用标准库 `urllib`（封装在 `netx.py` / `llm.py` / `media.py` 等）；
   模型调用走 `llm.py`，搜索走 DeepSeek 搜索 endpoint。
3. 数据持久化只用 `sqlite3`；备份、压缩、邮件等都用标准库实现。
4. `lint_imports.py` 的 A3 默认拒绝非标准库、非本地模块。

## 后果

- 新功能如果需要向量库、解析器或 SDK，要么用标准库实现，要么先通过新的 ADR 与用户确认引入依赖。
- 某些生态能力需要自己写薄封装（例如 deepseek 的思考字段、模型重试）。
- 测试也只用标准库；`run_tests.py` 通过子进程运行各个 `tests/selftest_*.py`。
