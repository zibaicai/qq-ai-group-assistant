"""传输层注册表：业务只通过 transport.current() 取。
"""
from __future__ import annotations

from transport.base import (
    Capabilities,
    Event,
    Transport,
    active_name,
    current,
    register,
    registered,
    use,
)

__all__ = [
    "Capabilities",
    "Event",
    "Transport",
    "active_name",
    "current",
    "register",
    "registered",
    "use",
]
