"""架构 lint 负例自检：确保规则真的会抓人（A3–A13）。不联网。"""
from __future__ import annotations

import lint_imports


def expect(rel: str, source: str, rule: str) -> None:
    problems = lint_imports.check_source(rel, source)
    assert any(f"[{rule}]" in p for p in problems), (rel, rule, problems)
    print(f"  {rule} 命中 {rel}")


def main() -> None:
    assert "persona_local" in lint_imports.LOCAL_ROOTS, "可选的 gitignored persona_local 应被允许"
    assert lint_imports.check_source("main.py", "from persona_local import CANON as X\n") == [], \
        "可选的 persona_local 缺失时不应触发 A3/A4"
    print("== 1. 分层与功能模块规则 ==")
    expect("main.py", "import features.stickers\n", "A5")
    expect("store/bad.py", "import roster\n", "A6")
    expect("transport/bad.py", "import agent\n", "A7")
    expect("persona.py", "import store\n", "A8")
    expect("features/stickers/bad.py", "import agent\n", "A9")
    expect("features/stickers/bad.py", "from tooling import app\n", "A9")

    print("== 2. 相对 import 与模块存在性 ==")
    expect("features/stickers/bad.py", "from ..episodic import milestones\n", "A10")
    expect("features/handoff.py", "from .stickers import library\n", "A10")
    expect("store/bad.py", "import store.not_here\n", "A4")
    expect("any.py", "import third_party_lib\n", "A3")

    print("== 3. 模型调用与存储边界 ==")
    expect("agent.py", 'X = "chat/completions"\n', "A11")
    expect("features/stickers/bad.py", 'SQL = "CREATE TABLE x(id)"\n', "A12")
    expect("features/stickers/bad.py", "import sqlite3\nsqlite3.connect('x')\n", "A13")

    print("== 4. 合法写法不误报 ==")
    valid = (
        "import feature_api\n"
        "import store\n"
        "from tooling.spec import tool\n"
        "from . import library\n"
    )
    assert lint_imports.check_source("features/stickers/ok.py", valid) == []
    print("  ok")
    print("\n自检通过。")


if __name__ == "__main__":
    main()
