"""工具层的公共出口。

骨架只从这里拿两样东西：
    registry.schemas()            → 给模型的工具列表
    runner.invoke(name, args, ctx) → 拿统一信封
"""
from __future__ import annotations

from .registry import Registry
from .runner import ToolRunner
from .spec import ToolContext, ToolResult, ToolSpec, tool

__all__ = [
    "Registry",
    "ToolRunner",
    "ToolContext",
    "ToolResult",
    "ToolSpec",
    "tool",
]
