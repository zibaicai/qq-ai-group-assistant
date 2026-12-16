"""架构检查：分层依赖 + 外置功能模块约束。

规则（默认拒绝）：
- 根目录每个 .py 必须登记在 ROOT_ALLOWED；未知文件直接报错
- features/ 下每个顶层模块/包必须在 features/__init__.py 里登记（由 load 加载）
- store/* 只能依赖 config/store
- transport/* 不得依赖业务/功能模块
- 纯契约模块（persona/slots/health/caps/feature_flags）保持纯净
- features/* 只能依赖下层（config、llm、netx、caps、media、store、transport、
  slots、persona、feature_api、feature_flags、tooling.spec），不得依赖
  agent/main/blocks/tooling.app 等编排层，也不得跨功能 import
- 核心根模块（除 feature_api）不得 import features
- 所有 import 必须是标准库或本地模块（零第三方依赖）
"""
from __future__ import annotations

import ast
import pathlib
import sys
from typing import Iterable

ROOT = pathlib.Path(__file__).resolve().parent

ROOT_ALLOWED = {
    "agent", "alerts", "backup_cloud", "blocks", "caps", "config", "feature_api",
    "feature_flags", "health", "identity", "lint_imports", "llm", "main", "media",
    "netx", "onebot", "persona", "persona_local", "proactive", "roster",
    "run_tests", "safety", "search", "slots", "social", "sync", "wsclient",
}

PURE_MODULES = ("persona.py", "slots.py", "health.py", "caps.py", "feature_flags.py")
PURE_ALLOWED = {"persona_local", "config"}

# features 实际允许的本地依赖（顶层或完整模块名）
FEATURE_ALLOWED_LOCAL = {
    "config", "feature_api", "feature_flags", "llm", "netx", "caps", "media",
    "store", "transport", "slots", "persona", "tooling.spec",
}
FEATURE_FORBIDDEN = {
    "agent", "blocks", "main", "tooling.app", "tooling.runner", "tooling.registry",
    "tooling.tools", "onebot", "roster", "search", "social", "sync",
}
STORE_ALLOWED = {"config", "store"}
TRANSPORT_ALLOWED = {"transport", "onebot", "netx", "wsclient", "caps", "config", "health"}

STDLIB = set(getattr(sys, "stdlib_module_names", ())) | {"__future__"}
LOCAL_ROOTS = {p.stem for p in ROOT.glob("*.py")} | {
    p.name for p in ROOT.iterdir() if p.is_dir() and (p / "__init__.py").exists()
    and p.name not in {"tests", "scripts"}
}


def module_of(path: pathlib.Path) -> str:
    return ".".join(path.relative_to(ROOT).with_suffix("").parts)


def imports_of(path: pathlib.Path) -> list[tuple[str, int]]:
    """返回 [(模块完整名/相对级别, level)]。"""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError) as exc:
        print(f"[lint] 跳过 {path.name}: {exc}")
        return []
    out: list[tuple[str, int]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                out.append((a.name, 0))
        elif isinstance(node, ast.ImportFrom):
            out.append((node.module or "", node.level))
    return out


def top(name: str) -> str:
    return name.split(".")[0]


def module_exists(name: str) -> bool:
    if not name:
        return True
    parts = name.split(".")
    base = ROOT.joinpath(*parts)
    return base.with_suffix(".py").exists() or (base / "__init__.py").exists()


def check_roots() -> list[str]:
    problems: list[str] = []
    for path in sorted(ROOT.glob("*.py")):
        if path.stem not in ROOT_ALLOWED:
            problems.append(f"根目录出现未登记模块 {path.name}（请归类并更新 ROOT_ALLOWED）")
    return problems


def check_feature_manifest() -> list[str]:
    problems: list[str] = []
    feat = ROOT / "features"
    items = []
    for p in sorted(feat.iterdir()):
        if p.name.startswith("__") or p.name == "__pycache__":
            continue
        if p.is_file() and p.suffix == ".py":
            items.append(p.stem)
        elif p.is_dir() and (p / "__init__.py").exists():
            items.append(p.name)
    loaded = set()
    init = feat / "__init__.py"
    if init.exists():
        tree = ast.parse(init.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.level == 1 and node.module is None:
                loaded.update(a.name for a in node.names)
    for name in items:
        if name not in loaded:
            problems.append(f"功能模块 features.{name} 没有在 features/__init__.py 中加载")
    return problems


def check_imports() -> list[str]:
    problems: list[str] = []
    files: list[pathlib.Path] = []
    for pattern in ("*.py", "store/*.py", "transport/*.py", "tooling/*.py",
                    "tooling/tools/*.py", "features/**/*.py"):
        files.extend(sorted(ROOT.glob(pattern)))
    seen: set[pathlib.Path] = set()
    for path in files:
        if path in seen:
            continue
        seen.add(path)
        rel = path.relative_to(ROOT).as_posix()
        is_feature = rel.startswith("features/")
        for name, level in imports_of(path):
            if not name:
                continue
            if level:
                # 相对 import：只允许 feature 内部或同包
                if level >= 3 and is_feature:
                    problems.append(f"{rel}: 相对 import 越过 features 边界（level={level}）")
                continue
            t = top(name)
            if t in STDLIB:
                continue
            if t not in LOCAL_ROOTS:
                problems.append(f"{rel}: 引入非标准库且非本地模块 {name}")
                continue
            if not module_exists(name):
                problems.append(f"{rel}: import 的本地模块不存在 {name}")
                continue
            # 核心不得 import features（loader 除外）
            if t == "features" and path.name != "feature_api.py":
                problems.append(f"{rel}: 核心模块不得 import {name}")
            if rel.startswith("store/"):
                if t not in STORE_ALLOWED:
                    problems.append(f"{rel}: 存储层不得依赖 {name}")
            elif rel.startswith("transport/"):
                if t not in TRANSPORT_ALLOWED:
                    problems.append(f"{rel}: 传输层不得依赖 {name}")
            elif path.name in PURE_MODULES:
                if t not in PURE_ALLOWED:
                    problems.append(f"{rel}: 纯契约模块不得依赖 {name}")
            elif is_feature:
                if t in FEATURE_FORBIDDEN:
                    problems.append(f"{rel}: 功能模块不得依赖编排层 {name}")
                elif t == "tooling":
                    if name != "tooling.spec":
                        problems.append(f"{rel}: 功能模块只能使用 tooling.spec，不得 {name}")
                elif t not in FEATURE_ALLOWED_LOCAL and t not in {"tooling"}:
                    problems.append(f"{rel}: 功能模块不得依赖 {name}")
    return problems


def main() -> int:
    problems = []
    problems += check_roots()
    problems += check_feature_manifest()
    problems += check_imports()
    if problems:
        for p in problems:
            print(f"[lint] {p}")
        print(f"\n发现 {len(problems)} 处架构问题")
        return 1
    print("架构检查通过（分层/功能模块/零依赖）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
