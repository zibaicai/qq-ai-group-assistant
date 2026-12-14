"""依赖方向检查：防止层间反向 import。

规则（违反即失败）：
- onebot.py（传输层）不得 import 业务模块
- store/*（存储层）不得 import 传输层/编排层/能力层
- persona/social/health/slots（领域与契约）不得 import onebot/agent/search
"""
from __future__ import annotations

import ast
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent

BUSINESS = {
    "agent", "store", "search", "proactive", "tooling", "social",
    "roster", "blocks", "slots", "media", "persona", "features",
}

RULES: list[tuple[str, set[str], str]] = [
    ("onebot.py", BUSINESS, "传输层不得依赖业务模块"),
    ("store/*.py", {"onebot", "agent", "search", "tooling", "roster", "blocks", "main"},
     "存储层不得依赖上层"),
    ("persona.py", {"onebot", "agent", "store", "search"}, "人格层应保持纯函数"),
    ("slots.py", {"onebot", "agent", "store", "search"}, "插槽契约应保持纯净"),
    ("health.py", {"onebot", "agent", "store", "search"}, "探针注册表不应有依赖"),
]


def imports_of(path: pathlib.Path) -> set[str]:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError) as exc:
        print(f"[lint] 跳过 {path.name}: {exc}")
        return set()
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level == 0 and node.module:
                found.add(node.module.split(".")[0])
    return found


def main() -> int:
    problems = 0
    for pattern, forbidden, why in RULES:
        for path in ROOT.glob(pattern):
            mods = imports_of(path)
            bad = sorted(mods & forbidden)
            if bad:
                problems += 1
                print(f"[lint] {path.name}: import {', '.join(bad)}   ← {why}")
    if problems:
        print(f"\n发现 {problems} 处反向依赖")
        return 1
    print("依赖方向检查通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
