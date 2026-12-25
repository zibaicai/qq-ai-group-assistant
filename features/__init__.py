"""外置功能模块加载器。

核心只认识 feature_api；具体有哪些功能在这里列出。
新增功能：在 features/ 下建包/模块，实现 register()，在此登记。
"""
from __future__ import annotations

_LOADED = False


def load() -> None:
    global _LOADED
    if _LOADED:
        return
    # 逐个加载；一个模块失败不影响其它模块
    mods = []
    try:
        from . import stickers
        mods.append(("stickers", stickers))
    except Exception as exc:  # noqa: BLE001
        print(f"[features] stickers 导入失败：{type(exc).__name__}: {exc}", flush=True)
    try:
        from . import episodic
        mods.append(("episodic", episodic))
    except Exception as exc:  # noqa: BLE001
        print(f"[features] episodic 导入失败：{type(exc).__name__}: {exc}", flush=True)
    try:
        from . import image_memory
        mods.append(("image_memory", image_memory))
    except Exception as exc:  # noqa: BLE001
        print(f"[features] image_memory 导入失败：{type(exc).__name__}: {exc}", flush=True)
    try:
        from . import handoff
        mods.append(("handoff", handoff))
    except Exception as exc:  # noqa: BLE001
        print(f"[features] handoff 导入失败：{type(exc).__name__}: {exc}", flush=True)
    try:
        from . import rule_learning
        mods.append(("rule_learning", rule_learning))
    except Exception as exc:  # noqa: BLE001
        print(f"[features] rule_learning 导入失败：{type(exc).__name__}: {exc}", flush=True)
    try:
        from . import learning
        mods.append(("learning", learning))
    except Exception as exc:  # noqa: BLE001
        print(f"[features] learning 导入失败：{type(exc).__name__}: {exc}", flush=True)
    try:
        from . import local_tasks
        mods.append(("local_tasks", local_tasks))
    except Exception as exc:  # noqa: BLE001
        print(f"[features] local_tasks 导入失败：{type(exc).__name__}: {exc}", flush=True)
    try:
        from . import host_ops
        mods.append(("host_ops", host_ops))
    except Exception as exc:  # noqa: BLE001
        print(f"[features] host_ops 导入失败：{type(exc).__name__}: {exc}", flush=True)
    for name, mod in mods:
        fn = getattr(mod, "register", None)
        if not fn:
            print(f"[features] {name} 缺少 register()", flush=True)
            continue
        try:
            fn()
        except Exception as exc:  # noqa: BLE001
            print(f"[features] {name}.register 失败：{type(exc).__name__}: {exc}", flush=True)
    _LOADED = True
