# 给编码代理的约定（AGENTS.md）

本仓库是 QQ 群 AI 助手「小蓝鱼」。开始改动前先读：

1. [ARCHITECTURE.md](ARCHITECTURE.md)：架构硬规则（带编号与强制方式）
2. [CONTRIBUTING.md](CONTRIBUTING.md)：提交、测试、协作流程
3. 相关功能设计：[docs/design/](docs/design/)
4. 相关架构决策：[docs/adr/](docs/adr/)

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
