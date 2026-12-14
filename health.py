"""健康探针注册表：各模块自己注册，接口层只负责汇总。

设计目的：让 onebot.py（传输层）不再 import 业务模块。
任何模块都可以在启动时注册一个 probe；probe 抛异常只影响它自己那一块。
"""
from __future__ import annotations

import traceback
from typing import Any, Callable

Probe = Callable[[], dict[str, Any]]

_PROBES: dict[str, Probe] = {}


def register(name: str, probe: Probe) -> None:
    """注册一个探针。同名覆盖（便于热替换）。"""
    _PROBES[name] = probe


def unregister(name: str) -> None:
    _PROBES.pop(name, None)


def registered() -> list[str]:
    return list(_PROBES)


def snapshot() -> dict[str, dict[str, Any]]:
    """调用所有探针；单个失败只记 error，不影响其它。"""
    out: dict[str, dict[str, Any]] = {}
    for name, probe in list(_PROBES.items()):
        try:
            value = probe()
            out[name] = value if isinstance(value, dict) else {"value": value}
        except Exception as exc:  # noqa: BLE001
            print(f"[health] probe={name} failed: {type(exc).__name__}", flush=True)
            detail = traceback.format_exc().strip().splitlines()[-1][:160]
            out[name] = {"error": type(exc).__name__, "detail": detail}
    return out
