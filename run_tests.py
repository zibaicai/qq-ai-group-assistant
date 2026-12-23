"""运行 tests/selftest_*.py 全部自检。

用法：
    python run_tests.py                # 全部
    python run_tests.py images handoff # 只跑部分（可带或不带 selftest_ 前缀）
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
TESTS = ROOT / "tests"


def _tests(selected: list[str]) -> list[Path]:
    files = sorted(TESTS.glob("selftest*.py"))
    if not selected:
        return files
    wanted = set()
    for name in selected:
        base = name[:-3] if name.endswith(".py") else name
        if base == "selftest":
            base = "selftest"
        elif not base.startswith("selftest_"):
            base = "selftest_" + base
        wanted.add(base)
    return [f for f in files if f.stem in wanted]


def main() -> int:
    selected = sys.argv[1:]
    files = _tests(selected)
    if not files:
        print("没有匹配的自检文件。")
        return 1
    env = dict(os.environ)
    old = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = str(ROOT) + (os.pathsep + old if old else "")
    # 自检里的 scene 适配器用 monkeypatch 的本进程 agent；不让生产 .env 的委托开关影响测试。
    env["HOST_DELEGATE"] = "0"
    failed: list[str] = []
    for f in files:
        print(f"=== {f.name} ===")
        proc = subprocess.run([sys.executable, "-u", str(f)], cwd=str(ROOT), env=env)
        if proc.returncode != 0:
            failed.append(f.name)
    print("=== lint_imports.py ===")
    proc = subprocess.run([sys.executable, "-u", str(ROOT / "lint_imports.py")],
                          cwd=str(ROOT), env=env)
    if proc.returncode != 0:
        failed.append("lint_imports.py")
    print()
    print(f"共 {len(files)} 个自检 + 架构检查，失败 {len(failed)} 项")
    for name in failed:
        print("  FAIL", name)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
