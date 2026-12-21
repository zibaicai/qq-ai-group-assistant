"""应用级单例：装配注册表与执行器。

骨架从这里取：
    registry.schemas()                  → 给模型
    runner.invoke(name, args, ctx)      → 拿信封
"""
from __future__ import annotations

import config
import feature_api
from tooling.registry import Registry
from tooling.runner import ToolRunner
from tooling.tools import SPECS
from scene_group_tools import GROUP_SPECS


def _deps() -> set[str]:
    deps: set[str] = set()
    if config.SEARCH_API_KEY or config.DEEPSEEK_API_KEY:
        deps.add("search_key")
    return deps


def build() -> tuple[Registry, ToolRunner]:
    feature_api.ensure_loaded()
    reg = Registry(config_path=config.DATA_DIR / "tools.json", deps=_deps())
    reg.register_all(SPECS)
    reg.register_all(GROUP_SPECS)
    reg.register_all(feature_api.tools())

    def _log(msg: str) -> None:
        import time as _t
        print(f"[{_t.strftime('%H:%M:%S')}] {msg}", flush=True)

    return reg, ToolRunner(reg, on_event=_log)


registry, runner = build()

def health() -> dict:
    """给 /health 用的工具层快照（由 health.py 注册调用）。"""
    return {
        "registered": len(registry.summary()),
        "active": len(registry.schemas(("group",))),
        "metrics": runner.metrics(),
    }
