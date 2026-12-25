"""功能开关：data/features.json 热读。

用途：临时关掉某个功能（注入块/工具/链路），不用改代码、不用重启下一轮生效。
外置功能模块（features/）统一用同名开关：stickers / image_memory / diary /
milestones / lessons / handoff / rule_learning。
"""
from __future__ import annotations

import json
import time
from typing import Any

import config
from config import DATA_DIR

_PATH = DATA_DIR / "features.json"
_CACHE: dict[str, Any] = {"mtime": -1.0, "data": {}}

DEFAULTS: dict[str, Any] = {
    "persona": True,
    "social": True,
    "member_card": True,
    "lexicon": True,
    "proactive": True,
    # 外置功能模块；默认值沿用旧 env 开关，features.json 可覆盖
    "stickers": bool(config.STICKER_ENABLED),
    "image_memory": True,
    "diary": True,
    "milestones": True,
    "lessons": True,
    "handoff": bool(config.HANDOFF_ENABLED),
    "rule_learning": True,
    "learning": bool(config.LEARNING_ENABLED),
    "local_tasks": bool(getattr(config, "LOCAL_TASKS_ENABLED", False)),
    "host_ops": bool(getattr(config, "HOST_AUTONOMY_ENABLED", False)),
    "groups": {},          # {"100000": {"lexicon": false, "stickers": false}}
    "tools": {},           # {"member_info": false}
}


def _load() -> dict[str, Any]:
    if not _PATH.exists():
        try:
            _PATH.write_text(json.dumps(DEFAULTS, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError:
            pass
        return dict(DEFAULTS)
    try:
        mtime = _PATH.stat().st_mtime
    except OSError:
        return dict(DEFAULTS)
    if _CACHE["mtime"] == mtime:
        return _CACHE["data"]
    try:
        data = json.loads(_PATH.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            data = {}
    except (OSError, ValueError):
        data = {}
    merged = {**DEFAULTS, **data}
    _CACHE["mtime"] = mtime
    _CACHE["data"] = merged
    return merged


def enabled(name: str, group_id: int | None = None, *, default: bool = True) -> bool:
    """全局开关 + 按群覆盖。"""
    data = _load()
    value = data.get(name, default)
    if group_id is not None:
        override = (data.get("groups") or {}).get(str(group_id)) or {}
        if name in override:
            value = override[name]
    return bool(value)


def tool_enabled(name: str) -> bool:
    data = _load()
    return bool((data.get("tools") or {}).get(name, True))


def snapshot() -> dict[str, Any]:
    data = _load()
    return {k: v for k, v in data.items() if k != "groups"}


def path() -> str:
    return str(_PATH)


def touch() -> float:
    """调试用：返回缓存时间戳。"""
    return float(_CACHE["mtime"])
