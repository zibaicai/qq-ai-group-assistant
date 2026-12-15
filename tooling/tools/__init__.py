"""工具包的公共出口：显式注册列表（顺序即 schema 顺序）。"""
from __future__ import annotations

from tooling.spec import ToolSpec

from . import files, group, images, memory, web

SPECS: list[ToolSpec] = [
    web.web_fetch,
    web.web_search,
    memory.search_history,
    memory.remember,
    memory.recall_memory,
    memory.set_address,
    memory.set_bot_alias,
    memory.record_correction,
    images.view_image,
    group.group_info,
    group.member_info,
    files.write_note,
]

__all__ = ["SPECS"]
