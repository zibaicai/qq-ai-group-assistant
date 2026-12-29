"""架构不变量检查（默认拒绝）。

规则编号与 docs/ARCHITECTURE.md 的规则表一一对应：
- A1 根目录模块必须登记
- A2 功能模块必须在 features/__init__.py 登记
- A3 只能 import 标准库或本地模块（零第三方依赖）
- A4 import 的本地模块必须存在
- A5 核心模块不得 import features（loader feature_api 除外）
- A6 store 层依赖白名单
- A7 transport 层依赖白名单
- A8 纯契约模块依赖白名单
- A9 功能模块只能依赖下层，禁止编排层/跨功能
- A10 功能模块相对 import 只能在同一功能包内
- A11 /chat/completions 只能在 llm.py
- A12 建表/改表 DDL 只能在 store/db.py
- A13 sqlite3.connect 只能在 store/db.py（备份脚本除外）

A14（feature_api 注册必须带 feature 名）是运行时契约，
由 tests/selftest_architecture.py 调用 feature_api.audit_registrations() 检查。
A15（QQ 官方 C2C 私聊场景隔离）由 tests/selftest_private_chat.py 检查。
"""
from __future__ import annotations

import ast
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent

ROOT_ALLOWED = {
    "addressing", "agent", "alerts", "backup_cloud", "blocks", "caps", "config", "feature_api",
    "feature_flags", "health", "host_cli", "host_client", "host_service", "identity", "lint_imports", "llm", "main", "media",
    "memory_activation", "memory_recall", "netx", "onebot", "persona", "persona_local", "proactive", "qq_text", "roster",
    "run_tests", "safety", "scene_c2c", "scene_context", "scene_group", "scene_group_blocks",
    "scene_group_tools", "scenes", "search", "self_profile", "slots", "social", "sync",
    "wsclient",
}

PURE_MODULES = ("persona.py", "slots.py", "health.py", "caps.py", "feature_flags.py")
PURE_ALLOWED = {"persona_local", "config"}
OPTIONAL_LOCAL = {"persona_local"}  # gitignored 可选本机人设，干净检出允许不存在

# 功能模块允许的本地依赖（顶层名或完整模块名）
FEATURE_ALLOWED_LOCAL = {
    "config", "feature_api", "feature_flags", "llm", "netx", "caps", "media",
    "safety", "store", "transport", "slots", "persona", "self_profile", "tooling.spec",
}
FEATURE_FORBIDDEN = {
    "agent", "blocks", "main", "tooling.app", "tooling.runner", "tooling.registry",
    "tooling.tools", "onebot", "roster", "search", "social", "sync",
}
STORE_ALLOWED = {"config", "store"}
TRANSPORT_ALLOWED = {"transport", "onebot", "netx", "wsclient", "caps", "config", "health"}

LLM_ENDPOINT_ALLOWED = {"llm.py", "lint_imports.py"}
DDL_ALLOWED = {"store/db.py", "lint_imports.py"}
SQLITE_CONNECT_ALLOWED = {"store/db.py", "backup_cloud.py", "lint_imports.py"}

STDLIB = set(getattr(sys, "stdlib_module_names", ())) | {"__future__"}
LOCAL_ROOTS = {p.stem for p in ROOT.glob("*.py")} | {
    p.name for p in ROOT.iterdir() if p.is_dir() and (p / "__init__.py").exists()
    and p.name not in {"tests", "scripts"}
}
# persona_local.py 是 gitignore 的本机可选人设；CI 全新检出中不存在，但 persona.py 允许导入它。
LOCAL_ROOTS.add("persona_local")


def imports_of(path: pathlib.Path) -> list[tuple[str, int]]:
    """返回 [(模块完整名, 相对级别)]；相对 import 的级别 > 0。"""
    try:
        source = path.read_text(encoding="utf-8")
    except OSError as exc:
        print(f"[lint] 跳过 {path.name}: {exc}")
        return []
    try:
        return _imports_from_source(source)
    except SyntaxError as exc:
        print(f"[lint] 跳过 {path.name}: {exc}")
        return []


def _imports_from_source(source: str) -> list[tuple[str, int]]:
    tree = ast.parse(source)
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
    base = ROOT.joinpath(*name.split("."))
    return base.with_suffix(".py").exists() or (base / "__init__.py").exists()


def check_roots() -> list[str]:
    problems: list[str] = []
    for path in sorted(ROOT.glob("*.py")):
        if path.stem not in ROOT_ALLOWED:
            problems.append(
                f"[A1] 根目录出现未登记模块 {path.name}（请归类并更新 ROOT_ALLOWED）"
            )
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
            problems.append(
                f"[A2] 功能模块 features.{name} 没有在 features/__init__.py 中加载"
            )
    return problems


def check_source(rel: str, source: str) -> list[str]:
    """检查一段源码，供文件扫描与负例测试共用。"""
    problems: list[str] = []
    rel = rel.replace("\\", "/")
    name = rel.rsplit("/", 1)[-1]
    is_feature = rel.startswith("features/")

    try:
        imports = _imports_from_source(source)
    except SyntaxError as exc:
        return [f"[syntax] {rel}: 无法解析：{exc.msg}"]
    for module, level in imports:
        if level:
            if is_feature and rel != "features/__init__.py":
                # 只允许同一功能包内的相对 import；top-level 功能模块禁止相对 import
                if level > 1 or rel.count("/") == 1:
                    problems.append(
                        f"[A10] {rel}: 相对 import 越过当前功能包（level={level}）"
                    )
            continue
        t = top(module)
        if t in STDLIB:
            continue
        if t not in LOCAL_ROOTS:
            problems.append(f"[A3] {rel}: 引入非标准库且非本地模块 {module}")
            continue
        if t not in OPTIONAL_LOCAL and not module_exists(module):
            problems.append(f"[A4] {rel}: import 的本地模块不存在 {module}")
            continue
        if t == "features" and not is_feature and name != "feature_api.py":
            problems.append(f"[A5] {rel}: 核心模块不得 import {module}")
        if rel.startswith("store/"):
            if t not in STORE_ALLOWED:
                problems.append(f"[A6] {rel}: 存储层不得依赖 {module}")
        elif rel.startswith("transport/"):
            if t not in TRANSPORT_ALLOWED:
                problems.append(f"[A7] {rel}: 传输层不得依赖 {module}")
        elif name in PURE_MODULES:
            if t not in PURE_ALLOWED:
                problems.append(f"[A8] {rel}: 纯契约模块不得依赖 {module}")
        elif is_feature:
            if t in FEATURE_FORBIDDEN:
                problems.append(f"[A9] {rel}: 功能模块不得依赖编排层 {module}")
            elif t == "tooling":
                if module != "tooling.spec":
                    problems.append(f"[A9] {rel}: 功能模块只能使用 tooling.spec，不得 {module}")
            elif t not in FEATURE_ALLOWED_LOCAL:
                problems.append(f"[A9] {rel}: 功能模块不得依赖 {module}")

    if "chat/completions" in source and rel not in LLM_ENDPOINT_ALLOWED:
        problems.append(f"[A11] {rel}: 模型对话 endpoint 只能写在 llm.py")
    if any(x in source for x in ("CREATE TABLE", "ALTER TABLE", "DROP TABLE")):
        if rel not in DDL_ALLOWED:
            problems.append(f"[A12] {rel}: 建表/改表 DDL 只能写在 store/db.py")
    if "sqlite3.connect" in source and rel not in SQLITE_CONNECT_ALLOWED:
        problems.append(f"[A13] {rel}: sqlite3.connect 只能写在 store/db.py")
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
        try:
            source = path.read_text(encoding="utf-8")
        except OSError as exc:
            problems.append(f"[A4] {rel}: 无法读取源文件：{exc}")
            continue
        problems.extend(check_source(rel, source))
    return problems


def main() -> int:
    problems = []
    problems += check_roots()
    problems += check_feature_manifest()
    problems += check_imports()
    if problems:
        for p in problems:
            print(f"[lint] {p}")
        print(f"\n发现 {len(problems)} 处架构问题（规则说明见 ARCHITECTURE.md）")
        return 1
    print("架构检查通过（规则 A1–A13；运行时契约 A14–A15 由自检覆盖）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
