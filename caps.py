"""当前平台能力快照。

传输层注册时写入（transport.use），业务模块只读。
这样工具/注入块可以按能力降级，而不需要 import transport（避免反向依赖）。
"""
from __future__ import annotations

from typing import Any

_STATE: dict[str, Any] = {"platform": "", "capabilities": {}}


def set_platform(platform: str, capabilities: dict[str, Any]) -> None:
    _STATE["platform"] = platform
    _STATE["capabilities"] = dict(capabilities or {})


def platform() -> str:
    return str(_STATE.get("platform") or "")


def capabilities() -> dict[str, Any]:
    return dict(_STATE.get("capabilities") or {})


def has(feature: str, default: bool = True) -> bool:
    """能力查询：没声明时按默认值（便于 OneBot 等全能力平台零配置）。"""
    value = (_STATE.get("capabilities") or {}).get(feature)
    return default if value is None else bool(value)
